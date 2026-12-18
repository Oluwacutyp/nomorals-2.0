# CAPS sweep — slice 90: slice-89 leftover totals staleness (slices 13, 20, 22–26, 28, 29, 31, 34, 35)

Branch: `feat/games-classes-improve-slice90`, base `3465c4c` (slice 89
head). Worktree: `~/workspace/nomorals-2.0-gc-s90`. Scratch/probes:
`~/workspace/cap-sweep-scratch/s90/`.

## Rebase onto main 7b6a339 (2026-12-18)

Re-pins re-derived live as **1015 / 265 / 284** (games 36, agents 137) —
same live values as slice 89's rebase (pre-89 live 1007 / 262 / 284).
Two further rebase-only adaptations: the visuals caps count 12 -> 16
(main's headless-3D work added the four `NM_VISUALS_3D_*` caps; the
`LIMIT_SPECS` list already carries them) and `MAX_MESSAGES` dropped from
`DELETED_DEAD` (102 names now — main's `partner/group_context.py`
defines `MAX_MESSAGES = 40` as a live constant, so the name is not
globally deleted on this chain).

## Verdicts at a glance

| # | Item | Verdict |
|---|------|---------|
| 1 | 12 pre-existing neighbour totals tests pinning 999 vs live 1008 | Fixed (test-side re-pin) — live registry is 1008 / 262 / 283, fully explained by slice 89's §2 accounting (§2) |
| 2 | No production change | None needed — every difference is legitimate registry growth + the 7 caps slice 89 surfaced; no cap dropped, none double-counted |

## 0. Baselines (pristine base 3465c4c, before any edit)

Reproduce (from the worktree root; `TMPDIR` set because /tmp is a
512 MB tmpfs):
`TMPDIR=~/workspace/cap-sweep-scratch/s90/tmp ~/.venv-s10/bin/python -m pytest tests/test_caps_slice13.py tests/test_caps_slice20.py tests/test_caps_slice22.py tests/test_caps_slice23.py tests/test_caps_slice24.py tests/test_caps_slice25.py tests/test_caps_slice26.py tests/test_caps_slice28.py tests/test_caps_slice29.py tests/test_caps_slice30.py tests/test_caps_slice31.py tests/test_caps_slice33.py tests/test_caps_slice34.py tests/test_caps_slice35.py -q`
— **12 failed, 395 passed** (407 total). Log:
`~/workspace/cap-sweep-scratch/s90/baseline_neighbours.log`.

Note on the total: slice 89 reported this neighbour set as 408
tests; re-measured here it is **407** (both the `--collect-only`
per-file counts and the baseline run's progress dots sum to 407).
The failure set is identical to slice 89's baseline, not just the
count — the same 12 tests:

| Test | Pinned | Live on base |
|---|---|---|
| `test_registry_totals_after_slice13` | count 999, unlimited 257, protective 283 | `assert 1008 == 999` |
| `test_registry_totals_after_slice20` | count 999, unlimited 257, protective 283 | `assert 1008 == 999` |
| `test_registry_totals_after_slice22` | count 999, unlimited 257, protective 283 | `assert 1008 == 999` |
| `test_registry_totals_after_slice23` | count 999, unlimited 257, protective 283 | `assert 1008 == 999` |
| `test_registry_totals_after_slice24` | count 999, unlimited 257, protective 283 | `assert 1008 == 999` |
| `test_registry_totals_after_slice25` | count 999, unlimited 257, protective 283 | `assert 1008 == 999` |
| `test_registry_totals_after_slice26` | count 999, unlimited 257, protective 283 | `assert 1008 == 999` |
| `test_registry_totals_after_slice28` | count 999, unlimited 257, protective 283 | `assert 1008 == 999` |
| `test_registry_totals_after_slice29` | count 999, unlimited 257, protective 283 | `assert 1008 == 999` |
| `test_registry_totals_after_slice31` | count 999, unlimited 257, protective 283 | `assert 1008 == 999` |
| `test_registry_totals_after_slice34` | count 999, unlimited 257, protective 283 | `assert 1008 == 999` |
| `test_registry_totals_after_slice35` | count 999, unlimited 257, protective 283 | `assert 1008 == 999` |

Slices 30 and 33 (pinned 1001 / 260 / 283 by slice 89, then
re-pinned to 1008 / 262 / 283) pass on this base, as expected.

## 1. Live registry totals, re-measured (not assumed)

`caps_data()` on the pristine base (`probe_live.py`):
**count 1008, unlimited 262, protective 283, unavailable []** —
exactly slice 89's post-fix totals. The totals have not moved
since slice 89, so slice 89's accounting is reused as-is (§2),
not re-derived.

Area diffs vs every one of the 12 files' `EXPECTED_AREAS`
(`probe_areas.py`): identical in all 12 files — only
`chat-jobs` 0 → 1, `documents` 10 → 11, `games` 28 → 35.
No other area differs in any file.

## 2. Accounting reused from slice 89 (999 → 1008)

Slice 89's doc (`docs/CAPS_SWEEP_SLICE89.md`, §2) accounts for
the whole gap, verified here against the live registry:

- **Slice 36** (`4e6f4ab`): `+1 chat-jobs` —
  `NM_CHAT_JOB_MAX_ELAPSED_S` (default 0.0, unlimited).
- **Slice 44**: `NM_SKILL_MAX_DESCRIPTION` flipped finite → 0 —
  **+1 unlimited, no count change**.
- **Slice 45**: `+1 documents` —
  `NM_DOCUMENTS_READ_MAX_CHARS` (default 0, unlimited).
- **Slice 89**: `+7 games, +2 unlimited` — the seven caps in the
  five owner modules the slice-19 guard caught (chat_jobs, games
  arcade/cards, leagues, tournaments_seasons).

Arithmetic: count 999 + 1 + 1 + 7 = **1008**; unlimited
257 + 1 (chat-job) + 1 (skill flip) + 1 (documents) + 2 (games
`OFFLINE_HOURS` and `BANK_SIZE`, both default 0) = **262**;
protective 283 unchanged (none of the nine new caps is
protective). No cap was dropped, none is double-counted
(`register_cap` raises on a second registration with a different
default/area/description, and `caps_data()` reports
`unavailable == []`). Areas 96 → 97: `chat-jobs` is new
(slice 36).

## 3. Fix per test (test-side re-pin, slice 89's pattern)

For each of the 12 files (`tests/test_caps_slice{13,20,22,23,24,
25,26,28,29,31,34,35}.py`):

- Totals: `count 999 → 1008`, `unlimited_count 257 → 262`,
  `protective_count 283` unchanged.
- `EXPECTED_AREAS`: `games 28 → 35`, `documents 10 → 11`, add
  `"chat-jobs": 1` (own line at the end of the dict, as slice 89
  did in slice 19).
- Docstring: the slice-89 accounting note appended to the totals
  test's docstring ("Re-pinned slice 90: ..."), so the next
  reader sees why the pin moved. Slices 34/35 additionally note
  areas 96 → 97, and their module docstrings
  ("Registry: 994 -> 997 ..." / "Registry: 997 -> 999 ...")
  record the slice-90 re-pin.

Deliberately untouched: the `999` in slice 25's
`NM_SOCIAL_MOCK_SCREENS_MAX_BULK_DATA` spec (a cap default
value, not a registry total), and the historical `249 -> 257`
accounting in slice 29's docstrings (slice 29's own change,
still true as history). No display pins (headers/remainders)
exist in these 12 files — only the totals asserts — so none
needed re-pinning. No production code touched.

## 4. After-results

- 14 neighbour files (407 tests): **407 passed, 0 failed**
  (baseline 12 failed, 395 passed). Log:
  `~/workspace/cap-sweep-scratch/s90/after_neighbours.log`.
- The 12 re-pinned tests run by name: **12 passed**.
- Boot: `python -m nomorals doctor` in an isolated `NM_HOME`
  (fresh temp dir): **exit 0**. It prints `NoMorals Core 0.1.0
  profile=workstation` and a fresh empty database; it does NOT
  print "Devon: ready" (doctor never does — not claimed). Notes
  in its output are pre-existing environment facts: no LLM
  provider configured (scripted mock provider warning), native
  libs not built (pure-Python fallback), some optional packages
  missing (yt_dlp, torch, transformers, huggingface_hub, peft)
  with fallbacks. Log:
  `~/workspace/cap-sweep-scratch/s90/doctor.log`.
- `ruff check` on the 12 touched files: **25 findings before,
  25 after, identical set** (pre-existing findings, not fixed —
  out of scope); only line numbers shifted past the added
  docstring lines, as expected. Logs:
  `~/workspace/cap-sweep-scratch/s90/ruff_before.log`,
  `~/workspace/cap-sweep-scratch/s90/ruff_after.log`.

## 5. Leftovers

- None from this slice's scope: all 12 assigned totals tests
  are green and the neighbour set is fully green.
- Standing gaps inherited from slice 89 (unchanged, not this
  slice's scope): `_ENV_MAP` still lacks
  `NM_MATH_LEAGUE_BANK_SIZE`, `NM_MATH_LEAGUE_SET_SIZE`,
  `NM_FILM_LEAGUE_WEEKS` and `NM_CHAT_JOB_MAX_ELAPSED_S` (same
  standing as `NM_DOCUMENTS_READ_MAX_CHARS`); no test enforces
  them today.
- Live-box proof (Telegram/WhatsApp taps, user's Windows box)
  was never claimed — this VM only.
