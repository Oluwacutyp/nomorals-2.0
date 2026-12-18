# CAPS sweep — slice 91: `_ENV_MAP` entries for the slice-89 leftover caps

Branch: `feat/games-classes-improve-slice91`, base `feb6617` (slice 90
head). Worktree: `~/workspace/nomorals-2.0-gc-s91`. Scratch/probes:
`~/workspace/cap-sweep-scratch/s91/`.

## Verdicts at a glance

| # | Item | Verdict |
|---|------|---------|
| 1 | 4 registered caps missing from `_ENV_MAP` | Fixed (production) — 4 `direct:` entries, slice-89 pattern (§3) |
| 2 | `test_slice13_keys_in_env_map` passes despite the gap | Analysed — it only covers a fixed prefix list; none of `NM_MATH_`, `NM_FILM_`, `NM_CHAT_JOB_` is in it, so it passed vacuously (§2) |
| 3 | Coverage so the map can't silently lose them again | New focused test file `tests/test_caps_slice91.py` (5 tests), slice-20 style — extending slice 13's prefix list would change what slice 13 pins (§4) |
| 4 | End-to-end: env var changes the effective value | Proven per key, including a fresh-interpreter probe for the import-time league caps (§5) |
| 5 | Leftovers | 11 `NM_DOCUMENTS_*` caps still missing from `_ENV_MAP` — listed, out of scope (§7) |

## 0. Baselines (pristine base `feb6617`, before any edit)

Reproduce (from the worktree root; `TMPDIR` set because /tmp is a
512 MB tmpfs):
`TMPDIR=~/workspace/cap-sweep-scratch/s91/tmp ~/.venv-s10/bin/python -m pytest tests/test_caps_slice13.py tests/test_caps_slice19.py -q`
— **46 passed, 0 failed**. Log:
`~/workspace/cap-sweep-scratch/s91/baseline_13_19.log`.

Neighbour baselines (18 files: slices 20–35, 44, 6):
**548 passed, 0 failed** (slice 90's re-pin to 1008 / 262 / 283 holds).
Log: `~/workspace/cap-sweep-scratch/s91/baseline_neighbours.log`.

`ruff check nomorals/core/config.py`: **33 errors before** (pre-existing;
see §6).

## 1. Registration evidence (pristine base)

Probe (`probe_prefixes.py`, via `caps_data()` so the registry is full):
**count 1008, unavailable []**. All four keys registered, all absent
from `_ENV_MAP`:

| Key | Default | Area | Owner module | Registration site |
|---|---|---|---|---|
| `NM_MATH_LEAGUE_BANK_SIZE` | 0 (unlimited) | games | `nomorals.games.leagues` | `nomorals/games/leagues.py:87` |
| `NM_MATH_LEAGUE_SET_SIZE` | 5 | games | `nomorals.games.leagues` | `nomorals/games/leagues.py:92` |
| `NM_FILM_LEAGUE_WEEKS` | 4 | games | `nomorals.games.leagues` | `nomorals/games/leagues.py:98` |
| `NM_CHAT_JOB_MAX_ELAPSED_S` | 0.0 (unlimited) | chat-jobs | `nomorals.agents.partner.chat_jobs` | `nomorals/agents/partner/chat_jobs.py:75` |

Provenance (per slice 89's §2 accounting): the three league caps are
games slice 40 (`42ab2bb`); the chat-job cap is slice 36. No new hard
cap is introduced: defaults are unchanged, and the two 0 defaults are
already unlimited per the unlimited-default convention.

## 2. The coverage-test analysis — why slice 13 passed anyway

`test_slice13_keys_in_env_map` (`tests/test_caps_slice13.py:179`)
asserts every registered cap whose key starts with one of its fixed
prefixes is in `_ENV_MAP`:

```python
prefixes = ("NM_BOOKS_", "NM_BROWSER_", "NM_COMMERCE_",
            "NM_CONNECTOR_", "NM_AUDD_", "NM_LEONARDO_",
            "NM_YOUTUBE_", "NM_AWS_", "NM_DROPBOX_", "NM_MQTT_",
            "NM_SLACK_", "NM_TWILIO_", "NM_X_", "NM_WEBHOOKS_",
            "NM_FINANCE_", "NM_HEALTH_", "NM_LEGAL_",
            "NM_MARKETING_", "NM_MAPS_", "NM_GAMES_")
```

The four keys start with `NM_MATH_`, `NM_FILM_` and `NM_CHAT_JOB_` —
none of which is in that list (the league caps are *not* `NM_GAMES_*`
caps, despite living in area `games`). So the test passed vacuously
on the base while the gap stood — verified: it is green in the §0
baseline and the probe confirms all four keys missing from the map.

The prefix sets are exact, not open-ended: the live registry has
only these keys under each prefix — `NM_MATH_` → the 2 league keys,
`NM_FILM_` → the 1 league key, `NM_CHAT_JOB_` → the 1 chat-job key
(`NM_CHAT_` as a whole has one more, `NM_CHAT_MEDIA_MAX_MB`, which
is already mapped). Extending slice 13's tuple with those three
prefixes would therefore not fail on anything else — but it *would*
change what slice 13 pins (its docstring: "Every registered slice-13
knob is accounted for in _ENV_MAP"; these four are slice-36/40
knobs, not slice-13 knobs). So, per the slice brief, the coverage is
a focused test instead of an edit to slice 13 (§4).

## 3. The fix (production, `nomorals/core/config.py`)

Four `direct:` entries in the alphabetical `direct:` run of
`_ENV_MAP`, exactly the pattern slice 89 used for the four newly
surfaced `NM_GAMES_*` caps (and slice 19 before it for
`NM_GAMES_ARENA_HOUSE_POWER_CAP`):

```python
"NM_CHAT_JOB_MAX_ELAPSED_S": "direct:nomorals/agents/partner/chat_jobs.py",
"NM_FILM_LEAGUE_WEEKS": "direct:nomorals/games/leagues.py",
"NM_MATH_LEAGUE_BANK_SIZE": "direct:nomorals/games/leagues.py",
"NM_MATH_LEAGUE_SET_SIZE": "direct:nomorals/games/leagues.py",
```

Placement: `NM_CHAT_JOB_MAX_ELAPSED_S` after
`NM_CHARACTERS_MAX_JOURNAL_ENTRIES` / before
`NM_COMMUNITY_DIGEST_LIMIT`; `NM_FILM_LEAGUE_WEEKS` after
`NM_FAILURE_STATUS_LIMIT` / before `NM_FONT_PREVIEW_MAX_CONCURRENT`;
the two `NM_MATH_LEAGUE_*` entries after
`NM_MAPS_ROUTING_SNAP_MAX_M` / before
`NM_MEDIA_CONTENTOPS_BEATS_MAX_BPM`. Each `direct:` target is the
module that actually reads the variable (leagues.py reads the three
league caps via module-level `register_cap` results; chat_jobs.py
reads its cap in `chat_job_max_elapsed_s()` via `env_float`).

## 4. Coverage test (new file `tests/test_caps_slice91.py`, 5 tests)

Following the slice-20 pattern (`test_slice20_keys_in_env_map`):

- `test_slice91_keys_in_env_map` — each of the four keys is in
  `_ENV_MAP` with the exact `direct:` value from §3.
- `test_slice91_keys_registered_with_right_defaults` — each key is a
  registered cap with the §1 default / area / owner module, and is
  not protective (via `caps_data()` + `registered_caps()`).
- `test_slice91_cap_values_follow_env` — `cap_value` follows the env
  var per key: default → probe → 0.
- `test_slice91_chat_job_resolver_follows_env` —
  `chat_job_max_elapsed_s()` is `None` by default, `120.0` with
  `NM_CHAT_JOB_MAX_ELAPSED_S=120`, `None` again with `=0`.
- `test_slice91_league_caps_take_effect_at_import` — fresh-interpreter
  probe (§5); the league caps resolve at import time, so this is the
  only honest end-to-end leg for them.

## 5. End-to-end probe results

Scratch probes (before the test file existed, then re-proven by it):

- League caps, fresh interpreter, env `BANK_SIZE=7, SET_SIZE=9,
  WEEKS=6`: module constants and behaviour read
  `7 9 6 9 6` — `_BANK_SIZE=7`, `_SET_SIZE=9`, `_FILM_WEEKS=6`,
  `MathLeague(id='x', group_id='g')._set_size()=9`,
  `FilmLeague(id='x', group_id='g').weeks=6`. Defaults without env:
  `0 5 4 5 4`. Log: `probe_e2e.py` (0.3 s per leg).
- Live resolution with env set (`probe_after.py`): `cap_value`
  returns 7 / 9 / 6 / 120.0; `chat_job_max_elapsed_s()` returns
  120.0; `direct_env_consumer` returns the §3 module for each key.
- Doctor's config audit (`config_env_status` with the four keys
  set): all four land in `set_direct`, `ignored: []` — an operator
  setting any of them now gets an honest "direct-read" answer
  instead of relying on the package-scan fallback.

## 6. After-results

- Affected files (`tests/test_caps_slice13.py`,
  `tests/test_caps_slice19.py`, `tests/test_caps_slice91.py`):
  **51 passed, 0 failed** (baseline 46 + 5 new).
  Log: `~/workspace/cap-sweep-scratch/s91/after_13_19_91.log`.
- Neighbour files (same 18 as baseline): **548 passed, 0 failed** —
  identical to baseline. Log:
  `~/workspace/cap-sweep-scratch/s91/after_neighbours.log`.
  (Neighbour after-run took 375 s vs 117 s baseline — it shared the
  box with the doctor run; same result, no failures.)
- Full missing sweep after the fix (`probe_after_fix.log`):
  **15 → 11** registered caps missing from `_ENV_MAP`; the four
  in-scope keys are gone from the list.
- Boot: `python -m nomorals doctor` in an isolated `NM_HOME`
  (fresh temp dir `doctor-home.fSSZrI`): **exit 0**. It prints
  `NoMorals Core 0.1.0 profile=workstation` and a fresh empty
  database (`nomorals.db` created, schema v0, 0 tables, integrity
  ok); it does NOT print "Devon: ready" (doctor never does — not
  claimed). No ERROR / Traceback in the log. The ✗ rungs in its
  output are pre-existing environment facts (scripted mock LLM
  provider, native libs not built, optional packages / provisioned
  engines missing), same class as slice 89's notes. Log:
  `~/workspace/cap-sweep-scratch/s91/doctor.log`.
- `ruff check` on touched files: `nomorals/core/config.py`
  **33 before, 33 after, same pre-existing set** (17× UP037,
  4× B033, 3× SIM102, 3× F601 duplicate-key, 2× SIM105, F541, F841,
  SIM108, W293 — none on the inserted lines; not fixed, out of scope);
  `tests/test_caps_slice91.py`: **clean** ("All checks passed!").

Registry totals are unchanged by this slice (count 1008, no cap
added or removed, no default changed) — only the map gained entries.

## 7. Leftovers

- **11 `NM_DOCUMENTS_*` caps still missing from `_ENV_MAP`**
  (same standing as before this slice; out of scope here):
  `NM_DOCUMENTS_JSON_MAX_DEPTH`, `NM_DOCUMENTS_MAX_GROUP_DEPTH`,
  `NM_DOCUMENTS_MAX_ITEM_DEPTH`, `NM_DOCUMENTS_MAX_PACKAGE_BYTES`,
  `NM_DOCUMENTS_MAX_PART_BYTES`, `NM_DOCUMENTS_MAX_SHEET_CELLS`,
  `NM_DOCUMENTS_MAX_XML_DEPTH`, `NM_DOCUMENTS_MAX_XML_ELEMENTS`,
  `NM_DOCUMENTS_OCR_MAX_PAGES`, `NM_DOCUMENTS_READ_MAX_CHARS`,
  `NM_DOCUMENTS_XML_MAX_DEPTH`. Registered in
  `nomorals/documents/limits.py` (via `_resolve`, e.g.
  `NM_DOCUMENTS_READ_MAX_CHARS` default 0 = unlimited at
  `limits.py:170`); no coverage test enforces the `NM_DOCUMENTS_`
  prefix today. A follow-up slice can add the 11 `direct:` entries
  (`direct:nomorals/documents/limits.py`) plus a focused test on the
  slice-91 pattern — verify each key's consuming module first, do
  not assume they all live in `limits.py`.
- Live-box proof (Telegram/WhatsApp taps, user's Windows box) was
  never claimed — this VM only.
