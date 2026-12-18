# CAPS SWEEP — Slice 66: duck-path `ensure_job` copy-on-unchanged

Base: `eba57ba` (slice 65 head). Branch: `feat/games-classes-improve-slice66`.
Worktree: `~/workspace/nomorals-2.0-gc-s66`. Verified clean at start
(`git status --porcelain` empty, `git log --oneline -1` = eba57ba).

## The leftover (slice 59, item 2)

> "Duck-path unchanged branch writes status fields into the
> scheduler's stored row (`existing.setdefault("status", "unchanged");
> existing["already_scheduled"] = True`): a `list_jobs()` row gains
> ephemeral `status`/`already_scheduled` keys. Harmless today — no
> caller reads status off a listed row — but it is the asymmetry the
> next reader will trip over; returning a copy there too (like create
> does) would make the duck path consistent, and is a small follow-up
> if anyone wants it. Not done here: it is a behaviour change beyond
> the decided contract fix, and no test or caller depends on it either
> way."

This slice does that follow-up, and only that.

## Item 1 — The leak, reproduced on the pristine base

Probe: `~/workspace/cap-sweep-scratch/s66/probe_ensure_copy.py`
(log `logs_probe_baseline.log`), run before any edit against
`nomorals/scheduler/ensure.py::ensure_job` on a duck fake (same shape
as the slice-59 contract-test fake: `list_jobs()` returns
`list(self.jobs)`, so the dicts inside are the stored rows).

Baseline (pristine `eba57ba`), duck path:

| Check | Result |
|---|---|
| create returns a copy, not the stored row | PASS |
| stored row has no `status`/`already_scheduled` after create | PASS |
| mutating create return does not touch stored row | PASS |
| **unchanged returns a copy, not the stored row** | **FAIL — `b is fake.jobs[0]` is `True`** |
| **stored row has no `status`/`already_scheduled` after unchanged** | **FAIL — row now carries both** |
| returned dict still carries `status="unchanged"` | PASS |
| returned dict still carries `already_scheduled=True` | PASS |
| returned dict carries same id/name as stored row | PASS |
| **mutating unchanged return does not touch stored row** | **FAIL — `PROBE_MUT` lands in the row** |

Stored row keys after the unchanged call:
`['PROBE_MUT', 'already_scheduled', 'id', 'kind', 'name', 'payload',
'routine', 'spec', 'status']` — the status stamp and a caller
mutation both leaked into storage.

The asymmetry, in the code (`nomorals/scheduler/ensure.py`,
unchanged branch, before):

```python
if not updates:
    if isinstance(existing, dict):
        existing.setdefault("status", "unchanged")
        existing["already_scheduled"] = True
        return existing            # the stored row itself
```

vs the create branch, which always did `out = dict(job)` and then
stamped the status fields onto the copy. Note also the second-order
effect slice 59 flagged: `setdefault("status", "unchanged")` means a
row once stamped `"created"` (impossible on this branch today, but
any row that ever carried a status) would keep reporting it — the
stamp is sticky, not per-call.

## Item 2 — The fix

`nomorals/scheduler/ensure.py`, unchanged branch only:

```python
if not updates:
    if isinstance(existing, dict):
        # Slice 66: return a copy, never the stored row — the
        # status stamp must not leak into storage, and no caller
        # may mutate the row through the returned dict.  Same
        # shape as the create branch (and as the canonical
        # Scheduler's unchanged return: scheduled=False).
        out = dict(existing)
        out.setdefault("name", name)
        out.update(status="unchanged", already_scheduled=True,
                   scheduled=False)
        return out
```

Two deliberate choices:

- `scheduled=False` is added to the copy, matching the canonical
  `Scheduler.ensure_job` unchanged return (`"scheduled": False` in
  `nomorals/agents/scheduler.py`). The old branch returned the row
  as-is, so it carried no `scheduled` key at all; the real path's
  callers already handle `scheduled=False` on unchanged, so no
  caller can be surprised by it.
- The non-dict `existing` branch is untouched: it already builds a
  fresh `{"id": ..., "name": ..., "status": "unchanged",
  "already_scheduled": True}` literal. Every other duck-path return
  was already a copy or a fresh literal (create: `dict(job)`;
  update_job: `dict(job)`; set_interval: fresh literal; remove+add:
  `dict(job)`). The unchanged dict branch was the only leak.

The docstring contract note was updated to say the duck path returns
a copy on *every* path, not just on create.

Probe after the fix (`logs_probe_after.log`): all 15 checks PASS on
both paths. Duck path: stored row after unchanged is exactly
`['id', 'kind', 'name', 'payload', 'routine', 'spec']` — what `add()`
stored, plus nothing. The returned dict still carries
`status="unchanged"` / `already_scheduled=True` / same id and name,
and mutating it leaves the row alone. Create-branch behaviour is
unchanged (same three PASSes before and after).

## Item 3 — The real `Scheduler.ensure_job`: slice 59's claim verified

Slice 59 said the real path "builds a fresh dict literal on every
return path". Verified, both by reading and by probe:

- Create: `return {**job, "status": "created", ...}` —
  `nomorals/agents/scheduler.py:2290`.
- Unchanged: `return {"id": row["id"], "name": job_name, ...
  "status": "unchanged", ...}` — `:2379`. The `row` comes from a DB
  query, so it is a fresh dict per call anyway; the return literal
  is fresh regardless.
- Updated: fresh literal off `fresh = self._find(row["id"]) or row`
  — `:2393`.

Probe (same script, real `Scheduler` over a `:memory:` DB): all 6
real-path checks PASS before **and** after the fix — mutating the
create return and the unchanged return both leave the stored row
(`list_jobs()` output, and the row re-fetched after each mutation)
untouched, and the stored row carries no `status` /
`already_scheduled` keys. **No fix needed on the real path; none
made.** Slice 59's claim holds.

## Test numbers: baseline vs after

Python: `~/.venv-s10/bin/python -m pytest … -q -p no:cacheprovider`,
`TMPDIR=~/workspace/cap-sweep-scratch/s66/tmp`. Logs in
`~/workspace/cap-sweep-scratch/s66/logs/`. (This pytest prints no
summary line under `-q`; counts are from `--collect-only` plus the
dot count on progress lines and the FAILED list.)

| Run | Collected | Baseline (eba57ba) | After fix |
|---|---|---|---|
| Registrar set, slice 59's 8 files (group_games, organs_wiring, scheduler_registrars, deadthings_games, gapfix_share, memory_burn_notes, travel_tracking, games_stores_home) | 339 → 340 | **339 passed, 0 failed, exit 0** | **340 passed, 0 failed, exit 0** |
| Unified-scheduler neighbours (scheduler_unification, gapfix_unified_scheduler, scheduler_facade_parity) | 36 | **36 passed, 0 failed, exit 0** | **36 passed, 0 failed, exit 0** |
| Combined after-fix run (11 files) | 376 | — | **376 passed, 0 failed, exit 0** (log `logs/after_all.log`, 376 dots on progress lines) |

The +1 is the new regression test
`test_duck_ensure_job_unchanged_returns_copy_not_stored_row`
(`tests/test_scheduler_registrars.py`), which pins the fix: stored
row keeps no status keys on either branch, mutating either return
leaves the row alone, the unchanged return still carries
`status="unchanged"` / `already_scheduled=True` / same id and name,
and the stored row is exactly what `add()` stored.

No test failed after the fix, so no test depended on the leak —
nothing had to be re-written to accommodate it. (Slice 59 already
established no production caller mutates the returned dict expecting
the row to change; the green run confirms it for the covered
callers.)

## Boot check

```sh
TMPDIR=~/workspace/cap-sweep-scratch/s66/tmp \
NM_HOME=~/workspace/cap-sweep-scratch/s66/nm_home_boot \
HOME=~/workspace/cap-sweep-scratch/s66/probe_home \
~/.venv-s10/bin/python -m nomorals doctor
# exit 0 (log: logs/doctor.log; ~6.5 min wall — slow init, not a hang)
```

Honest result: **exit 0 under the rebuilt `~/.venv-s10`** — the
slice-59 leftover (venv missing scipy, voice modules failing to
register, doctor exit 1) is **resolved**: no scipy / voice-module
failures anywhere in the log. The only 8 ✗ are the same
"not provisioned on this machine yet — provisions on demand" engines
as slices 56–59 (php-web, temurin-jdk, ghidra-headless, unblob,
binwalk, tshark, frida, gdb). The log also carries the expected
isolated-home warning that no LLM provider is configured, so Devon
runs on the scripted mock provider there. **"Devon: ready" does NOT
appear — `doctor` does not print that line, so it is not claimed.**
This slice touches one shared function and one test file; nothing
`doctor` loads is affected by it either way.

## Files changed

- `nomorals/scheduler/ensure.py` — duck-path unchanged branch now
  returns `dict(existing)` + status fields (`scheduled=False`,
  matching the canonical unchanged shape); docstring contract note
  updated to "a copy on every path".
- `tests/test_scheduler_registrars.py` — new
  `test_duck_ensure_job_unchanged_returns_copy_not_stored_row`
  regression test.
- `docs/CAPS_SWEEP_SLICE66.md` — this file.

## Leftovers

1. **Slice 58 leftover 2** (live verification on the user's box for
   the daily_quiz store move) and **leftover 4** (the wider `~/.devon`
   family outside the pattern) are untouched by this slice.
2. The 8 "not provisioned on this machine yet" engines (php-web,
   temurin-jdk, ghidra-headless, unblob, binwalk, tshark, frida, gdb)
   remain unprovisioned in this cell, as in slices 56–59 — they
   provision on demand and are not a slice-66 concern.
3. `doctor` took ~6.5 minutes wall in this cell (subsystem init);
   that is slowness, not a failure — exit 0.
