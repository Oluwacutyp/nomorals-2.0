# CAPS sweep — slice 89: slice-88 leftover totals staleness (slices 19/21/27/32)

Branch: `feat/games-classes-improve-slice89`, base `1bd09c7` (slice 88
head). Worktree: `~/workspace/nomorals-2.0-gc-s89`. Scratch/probes:
`~/workspace/cap-sweep-scratch/s89/`.

## Rebase onto main 7b6a339 (2026-12-18)

Re-derived live on the rebased tree as **1015 / 265 / 284** (games 36,
agents 137) — the pre-89 live totals on this chain are 1007 / 262 / 284,
so +8 count (+7 surfaced caps +1 phone-osint cap) and +3 unlimited
(+2 surfaced +1 phone-osint). Display pins: header `│ caps: 1015 ·`,
remainders +975 / +1013, zero-show rows 1015. The 1008 / 262 / 283 pins
above are the old chain's values and do not carry forward.
Two rebase-only adaptations beyond the pins: `nomorals.agents.phone_osint`
listed in `CAP_OWNER_MODULES` (+ `NM_AGENTS_PHONE_PRESENCE_LIMIT` in
`_ENV_MAP`) — main's phone-osint merge registers the cap but never listed
the module, so it was hidden from `caps_data()` and the slice-19 guard
failed on main itself; and the slice-33 spec tuple for
`NM_LYRIC_VIDEO_MAX_BYTES` restored to
`nomorals.music.lyric_video.common` — main moved the registration into
`lyric_video/common.py`, and the cherry-pick had carried the old chain's
`nomorals.music.lyric_video` spec.

## Verdicts at a glance

| # | Item | Verdict |
|---|------|---------|
| 1 | `test_registry_totals_after_slice19/21/27/32` (4× stale snapshot) | Fixed (test-side re-pin) — live registry is 1008 / 262 / 283, fully accounted for (§2) |
| 2 | `test_register_cap_sites_are_owner_modules` (slice 19 guard) | Fixed (production) — 5 owner modules were missing from `CAP_OWNER_MODULES`, hiding 7 caps from `nm core caps` (§3) |
| 3 | `test_caps_show_default_is_40_with_honest_remainder`, `test_caps_show_zero_shows_all`, `test_caps_show_small_number` (slice 19 display pins) | Fixed (test-side re-pin to 1008; remainders +968 / +1006) |
| 4 | Blast radius: `test_caps_slice30/33` totals (pinned 1001) | Re-pinned to 1008 / 262 / 283 — they were green on the base and the §3 production fix moves the registry under them |
| 5 | Blast radius: `test_slice13_keys_in_env_map` | Fixed (production) — the 4 newly surfaced `NM_GAMES_*` caps had no `_ENV_MAP` entry (§4) |

## 0. Baselines (pristine base 1bd09c7, before any edit)

Reproduce (from the worktree root; `TMPDIR` set because /tmp is a
512 MB tmpfs):
`TMPDIR=~/workspace/cap-sweep-scratch/s89/tmp ~/.venv-s10/bin/python -m pytest tests/test_caps_slice19.py tests/test_caps_slice21.py tests/test_caps_slice27.py tests/test_caps_slice32.py -q`
— **8 failed, 91 passed** (99 total). Log:
`~/workspace/cap-sweep-scratch/s89/baseline_4files.log`.

| Test | Pinned | Live on base |
|---|---|---|
| `test_registry_totals_after_slice19` | count 999, unlimited 257, protective 283 | `assert 1001 == 999` |
| `test_register_cap_sites_are_owner_modules` | no module calling `register_cap` outside `CAP_OWNER_MODULES` | 5 modules missing (see §3) |
| `test_caps_show_default_is_40_with_honest_remainder` | header `│ caps: 999 ·`, remainder `+959 more` | header `│ caps: 1001 · unlimited: 260 · protective: 283` |
| `test_caps_show_zero_shows_all` | `text.count("│  NM_") == 999` | 1001 (header unlimited reads 261 here — see note below) |
| `test_caps_show_small_number` | `… +997 more ` | `… +999 more ` (1001 − 2) |
| `test_registry_totals_after_slice21` | count 999, unlimited 257, protective 283 | `assert 1001 == 999` |
| `test_registry_totals_after_slice27` | count 999, unlimited 257, protective 283 | `assert 1001 == 999` |
| `test_registry_totals_after_slice32` | count 999, unlimited 257, protective 283 | `assert 1001 == 999` |

Note on the zero-show header: `caps_status()` counts a cap as
unlimited from its **current** value (`is_unlimited(current)`), so
with `NM_CORE_CAPS_SHOW=0` the `NM_CORE_CAPS_SHOW` cap itself
(default 40) counts as unlimited and the header reads 261, not
260. That is correct behaviour, not a bug; the test never asserts
the header, only the row count and the absence of a remainder line.

Neighbour baselines (same runner, 14 files, 408 tests):
**12 failed, 396 passed** — the totals tests of slices 13, 20, 22–26,
28, 29, 31, 34, 35 (all pinning 999 vs live 1001); slices 30 and 33
(pinning 1001) passed. Log:
`~/workspace/cap-sweep-scratch/s89/baseline_neighbours.log`.

## 1. Live registry totals, measured (not assumed)

`caps_data()` on the pristine base (`probe_live.py`):
**count 1001, unlimited 260, protective 283, unavailable []** —
exactly slice 51's measured values. Area diffs vs every one of the
four files' `EXPECTED_AREAS` (probe_areas.py): only `chat-jobs`
0 → 1 and `documents` 10 → 11. No other area differs.

## 2. What changed each total (999 → 1008)

The 999 pin predates three legitimate registry changes, all verified
against the code and git history:

- **Slice 36** (`4e6f4ab`): `+1 chat-jobs` —
  `NM_CHAT_JOB_MAX_ELAPSED_S` (default 0.0, unlimited),
  `nomorals/agents/partner/chat_jobs.py`.
- **Slice 44**: `NM_SKILL_MAX_DESCRIPTION` flipped finite → 0
  (align skill enforcement defaults) — **+1 unlimited, no count
  change** (per slice 51's accounting, re-verified here: the key is
  in the live registry with default 0).
- **Slice 45**: `+1 documents` —
  `NM_DOCUMENTS_READ_MAX_CHARS` (default 0, unlimited),
  `nomorals/documents/limits.py`.
- **Slice 89 (this slice, §3)**: `+7 games, +2 unlimited` — the
  seven caps in the five newly-listed owner modules (see §3).

Arithmetic: count 999 + 1 + 1 + 7 = **1008**; unlimited
257 + 1 (chat-job) + 1 (skill flip) + 1 (documents) + 2 (games
`OFFLINE_HOURS` and `BANK_SIZE`, both default 0) = **262**;
protective 283 unchanged (none of the nine new caps is
protective). No cap was dropped, none is double-counted
(`register_cap` raises on a second registration with a different
default/area/description, and `caps_data()` reports
`unavailable == []`).

## 3. The guard failure is production, not staleness (§2's +7)

`test_register_cap_sites_are_owner_modules` failed on the base with
5 modules calling `register_cap` but absent from
`CAP_OWNER_MODULES` (`probe_missing.py`):

| Module | Caps | Added by |
|---|---|---|
| `nomorals.agents.partner.chat_jobs` | `NM_CHAT_JOB_MAX_ELAPSED_S` (0.0, chat-jobs, unlimited) | slice 36 |
| `nomorals.games.games.arcade` | `NM_GAMES_CLICKER_OFFLINE_HOURS` (0, games, unlimited), `NM_GAMES_CLICKER_PRESTIGE_COST` (10000, games) | games slice 39 (`016d82e`) |
| `nomorals.games.games.cards` | `NM_GAMES_UNO_POINTS_TARGET` (500, games) | slice 47 (`4c8d817`) |
| `nomorals.games.leagues` | `NM_MATH_LEAGUE_BANK_SIZE` (0, games, unlimited), `NM_MATH_LEAGUE_SET_SIZE` (5, games), `NM_FILM_LEAGUE_WEEKS` (4, games) | games slice 40 (`42ab2bb`) |
| `nomorals.games.tournaments_seasons` | `NM_GAMES_BOUNTY_BONUS` (25, games) | slice 47 (`4c8d817`) |

`caps_data()` imports only `CAP_OWNER_MODULES`, so 7 of these 8
caps were **hidden** from `nm core caps` (probe: `HIDDEN` for all
except the chat-job cap, which was only visible via transitive
import). That is exactly the hiding the guard exists to prevent —
the same class slice 19 itself fixed for `nomorals.agents.limits`.

Fix (production, `nomorals/tools/core_surfaces.py`): the 5 modules
appended to `CAP_OWNER_MODULES` under a `# Slice 89:` comment
recording the provenance. After the fix, probe: all 8 caps `IN`,
**count 1008, unlimited 262, protective 283, unavailable []**,
games area 28 → 35, chat-jobs 1, documents 11. No new hard cap is
introduced: every new cap defaults to 0 (unlimited) or a finite
value the user can already override to 0 via env, per the
unlimited-default convention.

Re-pins (test-side, following slice 49/51's pattern — totals,
`EXPECTED_AREAS` games 28 → 35, documents 10 → 11, add
`"chat-jobs": 1`, docstring records the accounting):
`tests/test_caps_slice19.py`, `tests/test_caps_slice21.py`,
`tests/test_caps_slice27.py`, `tests/test_caps_slice32.py`.
Slice-19 display pins: header `999` → `1008`, remainder
`+959` → `+968` (1008 − 40), zero-show count `999` → `1008`,
small-number remainder `+997` → `+1006` (1008 − 2).

## 4. Blast radius: `_ENV_MAP` gap the surfacing exposed

Re-running the 14 neighbour files after §3 gave **13 failed**
(one more than baseline): `test_slice13_keys_in_env_map` now
reported the four newly visible `NM_GAMES_*` caps missing from
`_ENV_MAP` (`NM_GAMES_CLICKER_OFFLINE_HOURS`,
`NM_GAMES_CLICKER_PRESTIGE_COST`, `NM_GAMES_UNO_POINTS_TARGET`,
`NM_GAMES_BOUNTY_BONUS`). The test enforces every registered
`NM_GAMES_*` knob to be mapped; on the base the caps were hidden
so the test passed vacuously.

Fix (production, `nomorals/core/config.py`, alphabetical in the
`NM_GAMES_` run): four `direct:` entries pointing at the owner
modules — arcade, cards, tournaments_seasons. This mirrors slice
19's own fix for `NM_GAMES_ARENA_HOUSE_POWER_CAP` missing from
`_ENV_MAP`. Verified: `test_slice13_keys_in_env_map`,
`test_slice19_keys_in_env_map` and
`test_arena_house_power_cap_in_env_map` all pass.

The other three newly surfaced caps (`NM_MATH_LEAGUE_BANK_SIZE`,
`NM_MATH_LEAGUE_SET_SIZE`, `NM_FILM_LEAGUE_WEEKS`) and
`NM_CHAT_JOB_MAX_ELAPSED_S` are **not** in `_ENV_MAP` — no test
enforces their prefixes, and the map demonstrably does not cover
every cap (`NM_DOCUMENTS_READ_MAX_CHARS`, slice 45, is also
absent). Left as a known gap, not silently papered over.

Slices 30/33 re-pin: both pinned 1001 / 260 / 283 and were green
on the base; the §3 fix moves the registry to 1008 / 262 / 283
under them (games 28 → 35). Re-pinned the same way, with the
accounting note in each docstring, so this slice introduces no
regression.

## 5. After-results

- 4 assigned files: **99 passed, 0 failed** (baseline 8 failed,
  91 passed). The 8 assigned tests plus the 2 re-pinned neighbour
  totals tests were also run by name: **10 passed**.
- 14 neighbour files (408 tests): **12 failed, 396 passed** —
  identical to baseline: the same 12 pre-existing totals tests
  (slices 13, 20, 22–26, 28, 29, 31, 34, 35), now asserting
  `1008 == 999`. Log:
  `~/workspace/cap-sweep-scratch/s89/after_neighbours2.log`.
  Final 7-file check (4 assigned + 30 + 33 + 13): 180 passed,
  1 failed (only the pre-existing slice-13 totals test).
- Boot: `python -m nomorals doctor` in an isolated `NM_HOME`
  (fresh temp dir): **exit 0**. It prints `NoMorals Core 0.1.0
  profile=workstation` and a fresh empty database; it does NOT
  print "Devon: ready" (doctor never does — not claimed). Notes
  in its output are pre-existing environment facts: no LLM
  provider configured (scripted mock provider warning), native
  libs not built (pure-Python fallback), some optional packages
  missing (yt_dlp, torch, transformers, huggingface_hub) with
  fallbacks. Log: `~/workspace/cap-sweep-scratch/s89/doctor.log`.
- `ruff check` on touched files: **21 findings before, 21 after,
  identical set** (pre-existing I001 import-sorting findings, not
  fixed — out of scope); `nomorals/core/config.py`: **33 before,
  33 after, same set** (line numbers shifted +4 past the insertion
  point, as expected). No new ruff findings introduced.

## 6. Leftovers

- The 12 pre-existing neighbour totals failures (slices 13, 20,
  22–26, 28, 29, 31, 34, 35) still pin 999 against live 1008.
  They were already failing on the base and are out of this
  slice's scope; a follow-up slice can re-pin them to 1008 / 262
  / 283 with the §2 accounting (their `EXPECTED_AREAS` need the
  same games 28 → 35, documents 10 → 11, `chat-jobs: 1` deltas —
  verify per file, do not assume).
- `_ENV_MAP` still lacks `NM_MATH_LEAGUE_BANK_SIZE`,
  `NM_MATH_LEAGUE_SET_SIZE`, `NM_FILM_LEAGUE_WEEKS` and
  `NM_CHAT_JOB_MAX_ELAPSED_S` (same standing as
  `NM_DOCUMENTS_READ_MAX_CHARS`); no test enforces them today.
- Live-box proof (Telegram/WhatsApp taps, user's Windows box)
  was never claimed — this VM only.
