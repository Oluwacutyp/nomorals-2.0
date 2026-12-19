# Caps sweep — slice 170: close pre-existing learn-quiz start-honesty failure

## What this slice did

The one pre-existing failure in `tests/test_ten_packages_tier0.py`,
carried as-is by slices 160 and 168:
`test_learn_quiz_formats_real_but_start_honest` (line 176). It is now
green, 28/28 in the file, by a production-side wording fix in the one
place that produces the refusal — `nomorals/learn/chat.py::_quiz`
(the `quiz start` no-coverage branch). No test was touched, no
assertion weakened, no test skipped, no `.py` file added or removed.
The only census movement is +2 lines (the wording change is 5 lines
in, 3 out), re-derived with the slice-142 one-step regen in the same
commit.

Worktree `~/workspace/nomorals-2.0-gc-s170`, base `d11b704f`
(slice 169 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run — see the editable-install trap note below).
`TMPDIR=~/workspace/cap-sweep-scratch/s170/tmp`. All probes used a
sacrificial `HOME`.

## The failure (at base, reproduced)

`tests/test_ten_packages_tier0.py::test_learn_quiz_formats_real_but_start_honest`:

```python
def test_learn_quiz_formats_real_but_start_honest():
    formats = control_learn("quiz formats")
    assert "JAMB" in formats or "WAEC" in formats
    start = control_learn("quiz start jamb physics")
    assert "not available" in start
    assert "question bank" in start
```

Alone at base: 1 failed (`tier0_quiz_alone_before.txt`), line 180:

```
AssertionError: assert 'not available' in 'no bank questions for JAMB
Physics yet — the seed bank covers JAMB + WAEC × Mathematics +
English (/learn quiz bank). Nothing fabricated.'
```

Full file at base: 28 collected, **27 passed / 1 failed**
(`tier0_before_count.txt`). The `formats` assertion passed at base;
both `start` assertions failed on the first (`"not available"`).

## Diagnosis (with evidence, not the label)

Slices 160/168 labelled this "quiz start message changed". Verified
from the code, the probe, and the history — the label is accurate but
incomplete: the message changed because the behaviour genuinely
changed underneath it, and the test's honesty contract is still the
right contract.

### Probe evidence (verbatim)

`~/workspace/cap-sweep-scratch/s170/probe_quiz.py`
(`probe_before.txt` / `probe_after.txt`): calls
`control_learn("quiz formats")` and
`control_learn("quiz start jamb physics")` and prints both verbatim,
plus the bank load result.

Before:

```
=== formats ===
📝 Exam formats learn/ knows:
  • JAMB — 2 paper(s), negative marking: False
  • WAEC (generic) — 2 paper(s), negative marking: False
  • WAEC Physics — 4 paper(s), negative marking: False
Start one: /learn quiz start <exam> <subject>

=== start (quiz start jamb physics) ===
no bank questions for JAMB Physics yet — the seed bank covers JAMB +
WAEC × Mathematics + English (/learn quiz bank). Nothing fabricated.

'not available' in start: False
'question bank' in start: False
'no bank questions for JAMB Physics yet' in start: True
bank_summary: {'JAMB': {'Mathematics': 6, 'English': 6},
               'WAEC': {'Mathematics': 6, 'English': 6}}
questions_for(JAMB, Physics): []
questions_for(JAMB, Mathematics): 6 rows
```

After (same probe, same script):

```
=== start (quiz start jamb physics) ===
JAMB Physics quiz not available — no bank questions for JAMB Physics
yet — the seed question bank covers JAMB + WAEC × Mathematics +
English (/learn quiz bank). Nothing fabricated.

'not available' in start: True
'question bank' in start: True
'no bank questions for JAMB Physics yet' in start: True
```

### Classification — (b) stale pin in form, fixed on the production side

- **Not (a) production wrong in the strong sense:** the start path
  neither claims availability it lacks nor crashes nor fabricates.
  For JAMB Physics it returns an honest refusal, and for covered
  papers it genuinely runs: `questions_for("JAMB", "Mathematics")`
  returns 6 real rows, and `test_legacy_hygiene.py::
  test_learn_tool_quiz_bank_and_full_exam_flow` proves the full flow
  end to end (bank 24 questions, start serves 6, answer grades
  `Q1: correct`, status `1/6 answered`, finish reports).
- **Not (c) behaviour genuinely changed so the test is false:** the
  quiz start does NOT work for JAMB Physics — the bank has zero
  Physics rows (`questions_for` returns `[]`), so `"not available"`
  is still true. The bank being real for Maths/English does not make
  the Physics refusal false.
- **Not (d) environment gap:** the bank module
  (`nomorals/learn/questions.py`, 24 seed MCQs) is present in this
  cell and loads.
- **It is (b):** the pin is stale. The test was written when
  `quiz start` was honestly unavailable for everything (pre-bank),
  and its wording (`"not available"` / `"question bank"`) is from
  that era. The settled wording since the bank landed is pinned
  elsewhere — `tests/test_legacy_hygiene.py:142` asserts
  `"no bank questions for JAMB Physics yet"` on the same command
  through the `learn` brain tool.

### History evidence — when the wording/behaviour changed

- `git log --oneline -- nomorals/learn/questions.py`:
  `9f9f3607` (2026-12-12, "Census #24: legacy + impossible + learn
  + repo hygiene to standalone grade", merged as `5ae33837`) added
  the seed bank. Its module docstring says it outright: "Before
  this module, ``quiz start`` was honestly unavailable: ExamSim
  grades caller-supplied questions only and learn/ shipped no bank,
  so mock exams could never start. This is the first real bank —
  24 MCQs … anything without bank coverage still says so honestly
  instead of fabricating questions."
- `git log -S "no bank questions" -- nomorals/learn/chat.py`:
  the refusal wording arrived in the same census-#24 work
  (`5ae33837` / `9f9f3607`). The tier0 test's `"not available"` pin
  predates it and was never updated when the bank landed.
- The only other pin on this message anywhere in the repo is the
  legacy-hygiene one above (`grep "no bank questions"` over
  `tests/` + `nomorals/`).

### Why production-side, not a test re-pin (the slice-159 call)

Slice 159 made exactly this call and documented it: when the
settled wording is itself unclear to a user, prefer fixing
production's wording to say plainly what is missing over weakening
the test to match. Here the settled wording is honest but does not
say plainly that the quiz is unavailable — a user reading "no bank
questions … yet — the seed bank covers …" has to infer
unavailability, and the test's two demanded phrases are precisely
the intelligible refusal ("not available" + "question bank"). So
the fix puts both phrases into production's refusal, in plain
words, instead of re-pinning the test to drop them. The test keeps
both assertions at full strength, and the legacy pin keeps passing
because the new wording retains its exact substring (see below).

## What changed

| File | Change |
|---|---|
| `nomorals/learn/chat.py` (`_quiz`, `quiz start` no-coverage branch, ~line 262) | The refusal now reads `"{exam} {subject} quiz not available — no bank questions for {exam} {subject} yet — the seed question bank covers JAMB + WAEC × Mathematics + English (/learn quiz bank). Nothing fabricated."` (5 lines in, 3 out). Three properties, all deliberate: (1) contains `"not available"` — the tier0 test's first assertion; (2) says `"question bank"` (was "seed bank") — the second assertion; (3) retains the exact substring `"no bank questions for JAMB Physics yet"` — the `test_legacy_hygiene.py:142` pin keeps passing unchanged. The refusal is generated from `exam`/`subject`, so the same fix covers every uncovered combo (`quiz start waec physics`, `quiz start jamb chemistry`, …), not just the tested one. No other branch touched; the covered-paper path (ExamSim start, questions, grading) is untouched. |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): total lines 2,261,105 → **2,261,107** (+2), `nomorals/` lines 1,471,796 → **1,471,798** (+2); test functions 53,247, test files 2,556, total files 5,863 unchanged; date/branch → 2026-12-18 `feat/games-classes-improve-slice170`. |
| `docs/CAPS_SWEEP_SLICE170.md` | This doc. |

No test file was touched. The `_tmp_dbs` fixture was not touched
(diagnosis proved it is not the cause — the failing test does not use
it, and slice 168 already recorded that). No `.py` file was added or
removed between regen and commit.

## Before / after

### Touched file — `tests/test_ten_packages_tier0.py` (28 tests)

| | before (base) | after |
|---|---|---|
| collected | 28 | 28 |
| passed / failed / skipped | **27 / 1 / 0** (`tier0_before_count.txt`) | **28 / 0 / 0** (`tier0_after_count.txt`) |
| failure | `test_learn_quiz_formats_real_but_start_honest` (line 180, `"not available"`) | — none |

The fixed test alone: fails at base
(`tier0_quiz_alone_before.txt`), **passes after**
(`tier0_quiz_alone_after.txt`). The probe before/after shows both
outputs verbatim (see "Probe evidence" above).

### Neighbouring learn verbs

The full-file run is the before/after for the neighbouring learn
verbs in the same file (flashcards stats/review, unknown-verb usage,
tutor, mastery, WAEC/JAMB) — all 27 others passed before and all 28
pass after; none changed behaviour. The covered-paper quiz path is
pinned by `test_legacy_hygiene.py` (below), which also passes.

### Related pin file — `tests/test_legacy_hygiene.py` (21 tests)

The other file pinning this exact message
(`test_learn_tool_quiz_bank_and_full_exam_flow`, line 142: `"no bank
questions for JAMB Physics yet"`), plus the full end-to-end quiz
flow (start → answer → status → finish).

| | before (pristine-base extraction) | after (worktree) |
|---|---|---|
| collected | 21 | 21 |
| passed / failed | **21 / 0** (`legacy_before.txt`) | **21 / 0** (`legacy_after.txt`) |

The single quiz test alone after: 1 passed
(`legacy_quiz_after.txt`).

### Neighbours — standard 9-file set (249 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before (pristine-base extraction) | after (worktree) |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | **248 / 0 / 1** (`neighbours_before.txt`, 411 s) | **248 / 0 / 1** (`neighbours_after.txt`, 302 s) — identical |
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable: http_403) | same test, same count |

### Ruff on the touched file

Base-blob comparison (slice-161–169 lesson), not just the worktree
before-run: `git show d11b704f:nomorals/learn/chat.py` extracted to
scratch and ruffed, vs the worktree file after the edit.

| | base blob | after |
|---|---|---|
| `nomorals/learn/chat.py` | All checks passed! (`ruff_chat_base.txt`) | All checks passed! (`ruff_chat_after.txt`) |

Identical: zero findings before and after, nothing new on the
changed lines. No other file was touched, so there is nothing else
to compare. (For calibration, slice 169 recorded 1 pre-existing
I001 in `test_ten_packages_tier0.py` — that file was not touched
here.)

### Census regen + stale numbers

`regen_census.py` (slice-142 one-step, `regen.txt`): test functions
53,247 → **53,247** (unchanged), test files 2,556 (unchanged),
total files 5,863 (unchanged), total lines 2,261,105 →
**2,261,107** (+2, the wording change), `nomorals/` lines
1,471,796 → **1,471,798** (+2); files unchanged otherwise
(3,280 `nomorals/` files). Pasted into `README.md` (3 spots) and
`docs/SUITE_RUNTIME.md` (date/branch → 2026-12-18
`feat/games-classes-improve-slice170`) in the same commit, and
`tests/test_stale_numbers.py` passes **7/7** after regen
(`stale_after.txt`). No stale figure remains in either doc (grep for
`slice169`, `2,261,105`, `1,471,796` returns nothing). No `.py`
file was added or removed between regen and commit.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s170/nm_home_doctor`), run from
inside the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s170/tmp`.

- Exit code: **0**, single attempt, ~312 s (~5.2 min, 03:39:55 →
  03:45:07 UTC), captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 71.6GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–169. The 8 ✗ are all "not provisioned/installed
  on this machine yet — provisions on demand" items (php-web,
  temurin-jdk, ghidra-headless, unblob, binwalk, tshark, frida,
  gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s170/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` (or
`PYTHONPATH=<base extraction>` for the before-runs) from inside the
relevant tree with a `nomorals.__file__` guard asserting the
worktree/extraction copy. No run in this slice resolved to the
editable install's checkout (`~/workspace/nomorals-2.0/nomorals`).
The probe aborts unless the guard holds; the base-extraction runs
guarded the extraction path.

## Leftovers

- The seed bank still covers only JAMB + WAEC × Mathematics +
  English (24 questions). Every other exam/subject combo —
  Physics, Chemistry, Biology, Economics — still refuses honestly
  with this same message. Growing the bank (e.g. a Physics seed
  set) is real work for a later slice, not this one: the test's
  contract is honesty for uncovered papers, and that contract is
  now met.
- `tests/test_gapfix_camel.py` (3 chart/job tests) fails at base in
  this cell (`'pil'` rung where `'matplotlib'` is expected;
  matplotlib is not installed here) — pre-existing, unrelated,
  untouched (carried in slice 169's leftovers too).
- `~/MEMORY.md` changed twice during this slice from outside this
  conversation (another agent's notes: multi-browser
  account-creation mode, then its reframe into a registration
  load-test round; plus a slices 1–170 progress note). Unrelated
  to this slice; not touched here.
