# CAPS SWEEP — Slice 59: the `ensure_job` identity contract

Base: `8f42b80` (slice 58 head). Branch: `feat/games-classes-improve-slice59`.
Worktree: `~/workspace/nomorals-2.0-gc-s59`. Verified clean at start
(`git status --porcelain` empty, `git log --oneline -1` = 8f42b80).

## The leftover (slice 58, item 1)

> "`QuizJobTests::test_ensure_daily_quiz_job_idempotent` fails alone on
> the pristine base. The second call DOES return `'unchanged'` with the
> same id and no duplicate job — what fails is `assertIs(first, second)`.
> Root cause is in shared `scheduler/ensure.py`: on create it returns
> `dict(job)` (a copy), on unchanged it returns the scheduler's own row,
> so identity can never hold. The season-tick twin asserts only id
> equality and passes; no other registrar test asserts identity."

Two of those claims turned out to be wrong, and finding that out is
half this slice: **four** registrar tests assert return-identity, not
one — and the flight-track test's tail (spec-change leg) had never run
at all on pristine, because it failed earlier at `assertIs`.

## Decision: FIX THE TESTS — the contract is equality/status-only

Evidence (probe: `~/workspace/cap-sweep-scratch/s59/probe_contract.py`,
log `logs/probe_contract.log`):

1. **Both docstrings promise a status dict, never the stored object.**
   Shared `nomorals/scheduler/ensure.py::ensure_job`: "Upsert ``name``
   on ``scheduler``; returns a status dict. ``status`` is ``created`` |
   ``updated`` | ``unchanged``; the dict also carries ``id``/``name``/
   ``kind``/``next_run`` when known and ``already_scheduled``…".
   Canonical `nomorals/agents/scheduler.py::Scheduler.ensure_job`:
   "Returns ``{id, name, kind, next_run, status, changed,
   already_scheduled, enabled}``" — a value shape. Neither mentions
   identity, "same object", or "live row".
2. **Identity is impossible on the canonical path by construction.**
   `Scheduler.ensure_job` builds a fresh dict literal on every return
   path (`{**job, "status": "created", …}`, `{"id": row["id"], …
   "status": "unchanged", …}`, `{"id": row["id"], … "status":
   "updated", …}`). Probe on a real Scheduler over a temp DB:
   `first["id"] == second["id"]`, statuses `created` → `unchanged`,
   but `first is second` is `False`. Promising identity in the shared
   contract would be a lie the real scheduler cannot keep — fakes
   would pass a guarantee production breaks.
3. **The duck path is split by design.** Create returns `dict(job)` —
   a copy, so the status fields never pollute the scheduler's stored
   row; unchanged returns the stored row with status fields written
   into it. Probe: `a is fake.jobs[0]` is `False` (create copy),
   `b is fake.jobs[0]` is `True` (unchanged row).
4. **No production caller needs identity.** 86 files import the shared
   `ensure_job`, ~99 call sites. Every caller reads the return by
   value only — the dominant pattern is `{"scheduled":
   job.get("status") == "created", "already_scheduled":
   job.get("status") != "created", "status": job.get("status"),
   "job_id": job.get("id")}` (arena researcher, betdesk, dayrecord,
   email triage, marketdesk, morning briefing/pulse, motivation, news,
   opportunity, outcome steward, …). No caller uses `is` on the
   result, and no caller mutates the returned dict expecting the
   scheduler row to change.
5. **Fixing production the other way would break the status contract.**
   Returning the stored row on create would require writing the status
   fields into it — and the unchanged branch uses
   `existing.setdefault("status", "unchanged")`, so a row once stamped
   `"created"` would report `"created"` forever. The copy-on-create is
   load-bearing, not an accident.

So the `assertIs` assertions encode a false assumption, and the fix
belongs in the tests — plus one docstring sentence pinning the contract
at the source so it is not re-assumed.

## Item 1 — The sweep: every `assertIs` on an ensure result

`grep -rn "assertIs(" tests/` classified:

| Test | Result | Verdict |
|---|---|---|
| `test_group_games.py:285` QuizJob (`ensure_daily_quiz_job`) | `assertIs(first, second)` | **False assumption — fixed** |
| `test_gapfix_share.py:393` Share (`ensure_share_job`) | `assertIs(second, first)` | **False assumption — fixed** |
| `test_memory_burn_notes.py:321` Burn note (`ensure_burn_note_job`) | `assertIs(second, first)` | **False assumption — fixed** |
| `test_travel_tracking.py:1015` Flight track (`ensure_flight_track_job`) | `assertIs(second, first)` + `assertIsNot(third, first)` | **False assumption — fixed, plus a dead-leg repair (Item 2)** |
| `test_deadthings_games.py:1118` Invented challenge (`ensure_invented_game_challenge_job`) | `assertIs(job1, job2)` — **passes** | **Valid, untouched.** That registrar deliberately re-fetches the live row from `list_jobs()` after `ensure_job` and returns it ("Returns the live job row", `nomorals/games/jobs.py:201-222`). The identity is that registrar's own promise, not `ensure_job`'s. |
| `test_games_organs_wiring.py:152` Season tick twin | id equality only | Correct already; the model the four now follow. |
| `test_gapfix_scfix_service.py:135` `_ensure_page()` | page-cache reuse | Valid, unrelated to `ensure_job`. |
| `test_os_core.py:72` `ServiceRegistry.lookup` | cached lookup | Valid, unrelated. |
| `test_r10_startup_shutdown.py:51` signal handler | same handler reinstall | Valid, unrelated. |
| `test_voice_lifecycle.py:53` model lifecycle cache | cache hit | Valid, unrelated. |
| `test_partner_autonomy_ledger.py:106` `_autonomy_db()` | same db handle | Valid, unrelated. |

`ensure_schedule` (community/events, legal/portfolio, legal/regulatory,
marketing/guardrails, travel/watchers, triggers/saved_search) returns
`bool`, not a job — no identity question there; out of scope.

## Item 2 — The flight-track test hid a second defect

Fixing the flight test's `assertIs` exposed its never-run tail. On
pristine the test died at `assertIs`, so the spec-change leg never
executed. Two latent problems in it:

1. **The fake's `add()` assigned no id.** `ensure_job`'s remove+add
   path does `job_id = _job_field(existing, "id")`; with no id that is
   `None`, `if job_id is not None` skips the remove, and the new job
   is added alongside the stale one — `len(sched.jobs)` was 2, not 1.
   Fix: the fake now assigns a fresh unique id from a sequence counter
   (`self._seq += 1`, mirroring the season fake), not from
   `len(self.jobs)` — a first attempt with `len()` reused `"j0"` after
   the removal, so `third["id"] != first["id"]` still failed. The fake
   now models the real contract: `add()` returns a job with a fresh id.
2. **My first rewrite asserted `first["id"]` on the share/burn fakes
   and hit `KeyError: 'id'`** — those fakes also assign no id, and
   `ensure_job`'s contract says the dict carries `id` "when known".
   Those two tests now assert what their fakes support: `second["status"]
   == "unchanged"` + same name/spec/payload + one stored job. The quiz
   and flight fakes assign ids, so those two assert id equality like
   the season twin. The flight test's `assertIsNot(third, first)` became
   the strictly stronger `assertNotEqual(third["id"], first["id"])` +
   `third["status"] == "updated"`.

## Item 3 — What changed

- `nomorals/scheduler/ensure.py` — docstring only: a "Contract note
  (slice 59)" paragraph on `ensure_job` stating it returns a status
  dict, not the stored object, and callers must compare by
  `id`/`status`, never by `is`. No behaviour change.
- `tests/test_group_games.py` — quiz test: `assertIs` → id equality +
  `second["status"] == "unchanged"`, with the contract comment.
- `tests/test_gapfix_share.py`, `tests/test_memory_burn_notes.py` —
  share/burn tests: `assertIs` → status + name/spec/payload equality
  + one stored job, with the contract comment (and the note that these
  fakes assign no id).
- `tests/test_travel_tracking.py` — flight test: `assertIs` → id
  equality + status; `assertIsNot` → id inequality + `"updated"`; the
  fake's `add()` now assigns fresh sequence ids.
- `tests/test_scheduler_registrars.py` — new
  `test_ensure_job_contract_is_equality_not_identity`: pins the decided
  contract on **both** paths (real `Scheduler` over a temp DB, and a
  duck fake): same id, `created` → `unchanged`, one stored job, shared
  fields equal — and states in its docstring that no `assertIs` appears
  anywhere in the file, because identity is deliberately not promised.

## Test numbers: baseline vs after

Python: `~/.venv-s10/bin/python -m pytest … -q -p no:cacheprovider`,
`TMPDIR=~/workspace/cap-sweep-scratch/s59/tmp`. Logs in
`~/workspace/cap-sweep-scratch/s59/logs/`. (This pytest prints no
summary line under `-q`; counts are from `--collect-only` plus the
FAILED list.)

| Run | Collected | Baseline (8f42b80) | After fix |
|---|---|---|---|
| Targeted (4 fixed tests + new contract test + deadthings challenge test) | 6 | 4 failed, 2 passed (contract test is new) | **6 passed, exit 0** |
| Full registrar set (8 files: group_games, organs_wiring, scheduler_registrars, deadthings_games, gapfix_share, memory_burn_notes, travel_tracking, games_stores_home) | 338 → 339 | **334 passed, 4 failed** | **339 passed, 0 failed, exit 0** |

Baseline failures (all `assertIs` on ensure results):
`QuizJobTests::test_ensure_daily_quiz_job_idempotent`,
`TickTests::test_job_shape_and_ensure` (share),
`TickTests::test_job_shape_and_ensure` (burn notes),
`FlightTickToolTests::test_job_registered_every_15m`.
After: none. No other test was touched; `git status` after every run
shows only the six intended files.

## Boot check

```sh
TMPDIR=~/workspace/cap-sweep-scratch/s59/tmp \
NM_HOME=~/workspace/cap-sweep-scratch/s59/nm_home_boot \
HOME=~/workspace/cap-sweep-scratch/s59/probe_home \
~/.venv-s10/bin/python -m nomorals doctor
# exit 1 (log: logs/doctor.log)
```

Honest result: **exit 1 on the rebuilt venv, exit 0 on the system
python — and the difference is the venv, not this slice.** The venv
run's only failures are the 3 voice tool modules
(`voice_standalone`, `voice_live`, `voicestudio`) failing to register
with `ModuleNotFoundError: No module named 'scipy'`, plus the same 8
✗ "not provisioned on this machine yet — provisions on demand"
engines as slices 56–58 (php-web, temurin-jdk, ghidra-headless, unblob,
binwalk, tshark, frida, gdb). Proof: `~/.venv-s10/bin/python -c
"import scipy"` fails, while the system python has scipy 1.11.4; the
same `doctor` run under system python with
`PYTHONPATH=/home/hatch/.local/lib/python3.12/site-packages` (log:
`logs/doctor_syspython.log`) exits **0** with zero failed
registrations. This slice changes one docstring and five test files —
nothing `doctor` loads can be affected by it. **"Devon: ready" does NOT
appear — `doctor` does not print that line, so it is not claimed.**
Leftover: the rebuilt `~/.venv-s10` is missing scipy (and whatever
else the original venv had); it should be topped up from the repo's
`pyproject.toml` extras, or `doctor` will keep exiting 1 under it.

## Files changed

- `nomorals/scheduler/ensure.py` — contract note in the `ensure_job`
  docstring (doc-only).
- `tests/test_group_games.py`, `tests/test_gapfix_share.py`,
  `tests/test_memory_burn_notes.py`, `tests/test_travel_tracking.py`
  — the four `assertIs` registrar tests corrected to id/status/field
  equality; flight fake's `add()` now assigns fresh sequence ids.
- `tests/test_scheduler_registrars.py` — new contract-pinning test
  (both paths).

## Leftovers

1. **Rebuilt venv is missing scipy** (see Boot check): `doctor`
   exits 1 under `~/.venv-s10` because the voice modules cannot import
   it; exit 0 under system python. Top the venv up from the repo's
   extras.
2. **Duck-path unchanged branch writes status fields into the
   scheduler's stored row** (`existing.setdefault("status",
   "unchanged"); existing["already_scheduled"] = True`): a
   `list_jobs()` row gains ephemeral `status`/`already_scheduled`
   keys. Harmless today — no caller reads status off a listed row —
   but it is the asymmetry the next reader will trip over; returning a
   copy there too (like create does) would make the duck path
   consistent, and is a small follow-up if anyone wants it. Not done
   here: it is a behaviour change beyond the decided contract fix, and
   no test or caller depends on it either way.
3. **Slice 58 leftover 2** (live verification on the user's box for the
   daily_quiz store move) and **leftover 4** (the wider `~/.devon`
   family outside the pattern) are untouched by this slice.
