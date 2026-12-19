# Caps sweep — slice 172: close the two remaining live instances of the stale ensure-idempotency class

## What this slice did

The two remaining live instances of the exact stale class slice 171
closed, found by slice 171's full-suite grep and verified failing in
its worktree:

- `tests/test_gapfix_watch_loop.py::test_ensure_is_idempotent`
  (line 118, `ensure_watch_loop_job`)
- `tests/test_gapfix_group_rituals.py::test_ensure_ritual_job_idempotent_and_stale_replaced`
  (line 288, `ensure_group_ritual_job`)

Both are now green, 28/28 across the two files, by test-side re-pins
at the same strength as slice 171 — the tests pinned the old
return-the-job contract, superseded by the slice-59 status-dict
contract. No production file was touched, no assertion weakened, no
test skipped, no `.py` file added or removed. The rituals test needed
one more test-side repair: its `_Sched` fake never assigned an `id`,
so the canonical duck path could not remove the stale row on a spec
change (see Diagnosis). The only census movement is +18 lines
(the re-pins add 34 lines gross, 3 out; comments/blank lines do not
count), re-derived with the slice-142 one-step regen in the same
commit.

Worktree `~/workspace/nomorals-2.0-gc-s172`, base `9bef1e17`
(slice 171 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run — see the editable-install trap note below).
`TMPDIR=~/workspace/cap-sweep-scratch/s172/tmp`. All probes used a
sacrificial `HOME`.

## The failures (at base, reproduced)

### Watch loop — `test_ensure_is_idempotent` (line 118)

```python
def test_ensure_is_idempotent():
    from nomorals.agents.watcher import ensure_watch_loop_job

    sched = _Sched()
    first = ensure_watch_loop_job(sched)
    second = ensure_watch_loop_job(sched)
    assert second == first
    assert len(sched.jobs) == 1
```

Alone at base: 1 failed (`watch_alone_before.xml`), line 118:

```
AssertionError: assert {'already_sch...op tick', ...} == {'already_sch...op tick', ...}

Omitting 7 identical items, use -vv to show
Differing items:
{'already_scheduled': True} != {'already_scheduled': False}
{'status': 'unchanged'} != {'status': 'created'}
{'scheduled': False} != {'scheduled': True}
```

### Rituals — `test_ensure_ritual_job_idempotent_and_stale_replaced` (line 288)

```python
    sched = _Sched()
    first = ensure_group_ritual_job(sched)
    assert first["name"] == RITUAL_JOB
    assert first["spec"] == RITUAL_SPEC
    assert first["payload"]["tool"] == RITUAL_TOOL
    assert first["routine"] is True
    second = ensure_group_ritual_job(sched)
    assert second == first
    assert len(sched.jobs) == 1
    third = ensure_group_ritual_job(sched, spec="every 10m")
    assert third is not first and len(sched.jobs) == 1
    assert third["spec"] == "every 10m"
```

Alone at base: 1 failed (`rituals_alone_before.xml`), line 288,
with the same three differing keys:

```
AssertionError: assert {'already_sch...tick__'}, ...} == {'already_sch...tick__'}, ...}

Omitting 5 identical items, use -vv to show
Differing items:
{'status': 'unchanged'} != {'status': 'created'}
{'scheduled': False} != {'scheduled': True}
{'already_scheduled': True} != {'already_scheduled': False}
```

Both files together at base: 28 collected, **26 passed / 2 failed**
(`files_before.xml`) — these two tests are the only failures.

## Diagnosis (with evidence, not the label)

### Shared history — the contract moved under both tests

Both tests were written Dec 8 (`e6a9545e`), when all three sibling
ensures returned the stored job object itself on a spec match
(`return job`), so `second == first` held by identity:

- `nomorals/agents/watcher.py:644` at `e6a9545e`:
  `if job_spec == spec: _reconcile_overlap_skip(scheduler, job); return job`
- `nomorals/community/digest.py:571` at `e6a9545e`:
  `if job_spec == spec: return job`
- (same shape in `nomorals/health/drift.py`, fixed by slice 171)

The scheduler merge (`edaa14dc`, Dec 12) converted all three files
to delegate to the canonical `ensure_job`
(`nomorals/scheduler/ensure.py`), which returns a status dict.
Slice 59 (`9759d863`, Dec 16) pinned that contract explicitly —
"this returns a status *dict*, not the stored job object — identity
across calls is not promised. … callers must compare by
`id`/`status`, never by `is`" — and fixed four sibling registrar
tests with the same shape of mistake; slice 171 fixed the fifth
(health drift); these two are the sixth and seventh.

### Probe evidence (verbatim)

`~/workspace/cap-sweep-scratch/s172/probe_ensure.py`
(`probe_before.txt`): calls each ensure twice (plus a third call
with a new spec for rituals) on (a) a verbatim replica of each
test's `_Sched` fake and (b) the canonical `Scheduler` (real seam,
in-memory DB), and prints both returned dicts.

Watch-loop fake `_Sched`:

```
first : {'id': 'job-0', 'name': 'watch loop tick', 'spec': 'every 5m',
         'kind': 'tool', 'payload': {'tool': '__watch_loop_tick__',
         'args': {}}, 'routine': True, 'overlap_policy': 'skip',
         'status': 'created', 'already_scheduled': False,
         'scheduled': True}
second: {'id': 'job-0', 'name': 'watch loop tick', 'spec': 'every 5m',
         'kind': 'tool', 'payload': {'tool': '__watch_loop_tick__',
         'args': {}}, 'routine': True, 'overlap_policy': 'skip',
         'status': 'unchanged', 'already_scheduled': True,
         'scheduled': False}
second == first: False
differing keys: ['already_scheduled', 'scheduled', 'status']
stored jobs after both calls: 1
```

Watch-loop canonical `Scheduler` — the same shape, same id, same
three differing keys, one stored job:

```
first : {'id': '01MA680TSNH2C9CCQ0Y9E6KJ6B', 'name': 'watch loop tick',
         'kind': 'every', 'next_run': 1797653856.0218022,
         'status': 'created', 'changed': [], 'already_scheduled': False,
         'scheduled': True, 'enabled': True}
second: {'id': '01MA680TSNH2C9CCQ0Y9E6KJ6B', 'name': 'watch loop tick',
         'kind': 'every', 'next_run': 1797653856.0218022,
         'status': 'unchanged', 'changed': [], 'already_scheduled': True,
         'scheduled': False, 'enabled': True}
```

Rituals fake `_Sched` — idempotency leg identical in shape; the
stale leg diverges from the real scheduler:

```
first : {'name': 'group ritual tick', 'spec': 'every 5m', 'kind': 'tool',
         'payload': {'tool': '__group_ritual_tick__', 'args': {}},
         'routine': True, 'status': 'created',
         'already_scheduled': False, 'scheduled': True}
second: {'name': 'group ritual tick', 'spec': 'every 5m', 'kind': 'tool',
         'payload': {'tool': '__group_ritual_tick__', 'args': {}},
         'routine': True, 'status': 'unchanged',
         'already_scheduled': True, 'scheduled': False}
second == first: False
differing keys: ['already_scheduled', 'scheduled', 'status']
stored jobs after both calls: 1
third : {'name': 'group ritual tick', 'spec': 'every 10m', 'kind': 'tool',
         'payload': {'tool': '__group_ritual_tick__', 'args': {}},
         'routine': True, 'status': 'updated',
         'already_scheduled': True, 'changed': ['spec']}
stored jobs after third call: 2
fake stored rows after third call: [{'name': 'group ritual tick',
  'spec': 'every 5m', ...}, {'name': 'group ritual tick',
  'spec': 'every 10m', ...}]
```

Rituals canonical `Scheduler` — the stale leg works in production
(in-place upsert, same id, one stored row):

```
third : {'id': '01MA680VPDXF6M54MWQTF8H0JY', 'name': 'group ritual tick',
         'kind': 'every', 'next_run': 1797654156.9460483,
         'status': 'updated', 'changed': ['spec'],
         'already_scheduled': True, 'scheduled': False, 'enabled': True}
stored jobs after third call: 1
real stored rows after third call: [('01MA680VPDXF6M54MWQTF8H0JY',
  'group ritual tick', 'every 600s')]
```

### Classification

**Watch loop — (c) behaviour genuinely changed, test re-pinned.**
Not (a) production wrong: the second call creates nothing, updates
nothing, returns `status="unchanged"` with
`already_scheduled=True`, same id `job-0` on the fake and the same
ULID on the real scheduler — exactly the settled contract. Not (b)
fake wrong: the fake's duck path returns the same status values as
the canonical `Scheduler.ensure_job`, and its stored row carries no
status stamp. The new contract is proven from production code
(`ensure_job`'s docstring, `Scheduler.ensure_job`'s
created/unchanged returns) plus the sibling idempotency pins that
compare id/spec/status instead of whole dicts
(`tests/test_scheduler_registrars.py:182`,
`tests/test_gapfix_unified_scheduler.py:126`,
`tests/test_agents_scheduler_failures.py:609`, and slice 171's
health-drift re-pin).

**Rituals, idempotency leg — (c) behaviour genuinely changed, test
re-pinned.** Same evidence as the watch loop: the three-key diff is
identical on the fake and on the real scheduler, one stored job
after both calls, same id on the real scheduler.

**Rituals, stale leg — (b) test-side fake wrong, not production.**
Diagnosed separately, as required: the returned `third` dict is
correct on the fake too (`status="updated"`, `changed=["spec"]`,
`spec="every 10m"`), but the fake holds **2 stored rows** after the
third call while the real scheduler holds 1. The cause is in the
fake, not in `ensure_job`: the rituals `_Sched.add` never assigns an
`"id"` — it is the only one of the three sibling fakes that omits
one (the watch-loop fake assigns `f"job-{len(self.jobs)}"`, and the
real `Scheduler.add` always assigns a ULID). The canonical duck
path's remove+add fallback guards `if job_id is not None` before
` scheduler.remove(job_id)`, so with `job_id is None` it skips the
remove and appends, leaving the stale row. That guard is correct
production behaviour for the seam: `add` is contracted to return a
job with an id, and `remove_job_by_name` carries the same guard.

Why the stale leg passed before the merge: the old ensure called
`scheduler.remove(job_id)` with `job_id=None`, and the fake's
`remove(None)` filters `j.get("id") != None` — `None != None` is
False — so the id-less row was dropped by accident. The negative
control demonstrates it directly: the original fake goes from 1 job
to 0 jobs on `remove(None)` (`negative_control.txt`).

So the stale leg's expectation (`len(sched.jobs) == 1` after a spec
change) is still valid — it is the fake's `add` that fails to model
the real scheduler's seam. The fix is test-side: assign an id in the
fake's `add`, exactly like the watch-loop fake. No production change
is warranted: changing `ensure_job` to handle id-less rows would
alter shared production code used by ~99 registrars for a case the
real scheduler never produces.

### Why test re-pins, not a production change

Making either ensure return the stored job again would contradict
the settled slice-59 contract that ~99 registrar call sites rely on
(they read `status`/`id` from the result) and that the canonical
scheduler itself implements. Production is correct on both legs;
the tests' expectations — and, for the rituals stale leg, the fake's
`add` — are the stale parts.

### The re-pins (same strength, not weaker)

Watch loop:

```python
assert first["status"] == "created"
assert first["already_scheduled"] is False
assert second["status"] == "unchanged"
assert second["already_scheduled"] is True
assert second["id"] == first["id"]
for key in ("name", "spec", "kind", "payload", "routine",
            "overlap_policy"):
    assert second[key] == first[key]
assert len(sched.jobs) == 1
```

Rituals (idempotency leg plus the stale leg, with the fake's `add`
now assigning `"id": f"job-{len(self.jobs)}"` like the watch-loop
fake):

```python
assert first["status"] == "created"
assert first["already_scheduled"] is False
assert second["status"] == "unchanged"
assert second["already_scheduled"] is True
assert second["id"] == first["id"]
for key in ("name", "spec", "kind", "payload", "routine"):
    assert second[key] == first[key]
assert len(sched.jobs) == 1
third = ensure_group_ritual_job(sched, spec="every 10m")
assert third["status"] == "updated"
assert third["already_scheduled"] is True
assert third["changed"] == ["spec"]
assert third is not first and len(sched.jobs) == 1
assert third["spec"] == "every 10m"
assert sched.jobs[0]["spec"] == "every 10m"
```

The old whole-dict equality implied three things: same job fields,
one stored job, identical status. The first two are kept verbatim;
the third is replaced by the correct status pair
(created → unchanged), which is strictly more informative about
idempotency semantics than whole-dict equality. The stale leg keeps
its original assertions verbatim (`third is not first`,
`len(sched.jobs) == 1`, `third["spec"] == "every 10m"`) and adds the
status/`changed`/stored-row pins. No `id` inequality is asserted on
the stale leg: the real scheduler keeps the *same* id across a stale
update (in-place upsert), so asserting a new id would pin duck-path
behaviour that contradicts the real seam.

The re-pins are non-vacuous: a negative control
(`negative_control.py`, `negative_control.txt`) runs the same
assertion bodies against (a) a never-deduping scheduler
(`list_jobs` always `[]`) — both idempotency bodies fail as they
must; (b) a no-op-remove scheduler — the rituals stale leg fails on
`len(sched.jobs) == 1`; (c) the ORIGINAL id-less rituals fake — the
re-pinned body fails (`KeyError: 'id'`, and the probe shows 2 stored
rows after the third call), proving the fake's id assignment is
load-bearing, not cosmetic. No new test was added (the re-pins edit
the existing tests), so the "new test must fail on base" rule is met
by the old assertions failing at base plus these negative controls;
the re-pinned test files also pass 28/28 against pristine-base
production (`file_newtest_on_baseprod.xml`, fixed test files copied
into a `git archive 9bef1e17` extraction), proving production needed
no change.

## What changed

| File | Change |
|---|---|
| `tests/test_gapfix_watch_loop.py` (`test_ensure_is_idempotent`, ~line 118) | Whole-dict equality replaced by the status-pair + id + job-field re-pin above (12 lines in, 1 out). No other test touched; the `_Sched` fake, the `ensure` implementation, and every other test in the file are untouched. |
| `tests/test_gapfix_group_rituals.py` (`test_ensure_ritual_job_idempotent_and_stale_replaced`, ~line 288) | Fake's `add` now assigns an `id` (same scheme as the watch-loop fake); idempotency leg re-pinned as above and stale leg pinned with status/`changed`/stored-row assertions (22 lines in, 2 out). No other test touched. |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): total lines 2,261,112 → **2,261,130** (+18 — the re-pins' non-comment lines); test functions 53,247, test files 2,556, total files 5,863, `nomorals/` lines 1,471,798 unchanged; date/branch → 2026-12-18 `feat/games-classes-improve-slice172`. |
| `docs/CAPS_SWEEP_SLICE172.md` | This doc. |

No production file was touched. No `.py` file was added or removed
between regen and commit.

## Before / after

### Touched files — `tests/test_gapfix_watch_loop.py` (10 tests) + `tests/test_gapfix_group_rituals.py` (18 tests)

| | before (base) | after |
|---|---|---|
| collected | 28 | 28 |
| passed / failed / skipped | **26 / 2 / 0** (`files_before.xml`) | **28 / 0 / 0** (`files_after.xml`) |
| failures | `test_ensure_is_idempotent` (line 118, `second == first`); `test_ensure_ritual_job_idempotent_and_stale_replaced` (line 288, `second == first`) | — none |

Each fixed test alone: fails at base
(`watch_alone_before.xml`, `rituals_alone_before.xml`), **passes
after** (`targets_alone_after.xml`). The probe before/after shows
the same created/unchanged/updated behaviour (`probe_before.txt`,
`probe_after.txt` — identical except run-generated ULIDs and
timestamps on the real-scheduler sections, which is the correct
behaviour unchanged by the fix).

The neighbouring tests in the same files (register / stale-spec /
None / the tick, briefing-provider and tool tests in the watch-loop
file; the ritual tick / corrupt-file / isolation-guard tests in the
rituals file) all passed before and all pass after; none changed
behaviour. The re-pinned test files run against pristine-base
production also pass 28/28 (`file_newtest_on_baseprod.xml`).

### Neighbours — standard 9-file set (249 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before (pristine base, worktree clean at 9bef1e17) | after (worktree) |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | **248 / 0 / 1** (`neighbours_before.xml`, 313 s) | **248 / 0 / 1** (`neighbours_after.xml`, 284 s) |
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable: site_error) | same test (live Boomplay search unavailable: http_403) |

The failure sets are identical: zero failures in both runs, the
same single known skip (`test_9_boomplay_search_live`, live Boomplay
search unavailable — the site-error detail differs between runs,
http_403 vs site_error, because it is a live-site probe, not a code
difference). No slots timing flake appeared in either run this
slice.

### Ruff on the touched files

Base-blob comparison (slice-161–169 lesson), not just the worktree
before-run: `git show 9bef1e17:<path>` extracted to scratch and
ruffed, vs the worktree files after the edit.

| | base blob | after |
|---|---|---|
| `tests/test_gapfix_watch_loop.py` | All checks passed! (`ruff_base.txt`) | All checks passed! (`ruff_after.txt`) |
| `tests/test_gapfix_group_rituals.py` | All checks passed! (`ruff_base.txt`) | All checks passed! (`ruff_after.txt`) |

Identical: zero findings before and after, nothing new on the
changed lines. No other file was touched, so there is nothing else
to compare.

### Census regen + stale numbers

`regen_census.py` (slice-142 one-step, `regen.txt`): test functions
53,247 → **53,247** (unchanged), test files 2,556 (unchanged),
total files 5,863 (unchanged), total lines 2,261,112 →
**2,261,130** (+18, the re-pins' non-comment lines),
`nomorals/` lines 1,471,798 → **1,471,798** (unchanged); files
unchanged otherwise (3,280 `nomorals/` files). Pasted into
`README.md` (3 spots) and `docs/SUITE_RUNTIME.md` (date/branch →
2026-12-18 `feat/games-classes-improve-slice172`) in the same
commit, and `tests/test_stale_numbers.py` passes **7/7** after
regen (`stale_after.xml`). No stale figure remains in either doc
(grep for `slice171`, `2,261,112`, `1,471,796` returns nothing).
No `.py` file was added or removed between regen and commit.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s172/nm_home_doctor`), run from
inside the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s172/tmp`.

- Exit code: **0**, single attempt, ~331 s (04:23:39 →
  04:29:10 UTC), captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 71.0GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–171. The 8 ✗ are all "not provisioned/installed
  on this machine yet — provisions on demand" items (php-web,
  temurin-jdk, ghidra-headless, unblob, binwalk, tshark, frida,
  gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s172/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` (or
`PYTHONPATH=<base extraction>` for the base-production runs) from
inside the relevant tree with a `nomorals.__file__` guard asserting
the worktree/extraction copy. No run in this slice resolved to the
editable install's checkout (`~/workspace/nomorals-2.0/nomorals`).
The probe aborts unless the guard holds; the base-extraction runs
guarded the extraction path. (One tooling note: pytest's
`--junitxml=~/...` path resolved under the sacrificial `HOME` in
slice 171's runs — this slice used absolute `/home/hatch/...`
paths throughout, so the XML files landed where intended.)

## Leftovers

- `tests/test_gapfix_camel.py` (3 chart/job tests) fails at base in
  this cell (`'pil'` rung where `'matplotlib'` is expected;
  matplotlib is not installed here) — pre-existing, unrelated,
  untouched (carried in slice 169's, slice 170's and slice 171's
  leftovers too).
- With these two fixed, slice 171's full-suite grep for the stale
  `second == first` / `assertIs` class has no remaining live
  instances of the ensure-status-dict shape: the other hits checked
  by slice 171 are different shapes (page objects, cached
  singletons) and were verified out of scope then. No further
  slice-59-class stragglers are known.
- The rituals fake's id-less `add` was the only one of the three
  sibling fakes without an id (health drift's fake also omits ids,
  but it has no stale leg, so the omission is unobservable there).
  If a stale-spec leg is ever added to the health-drift test, its
  fake will need the same id assignment — noted here so the next
  reader does not re-diagnose it.
