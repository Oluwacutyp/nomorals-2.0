# CAPS SWEEP — Slice 105: slice-99 leftover, `test_3_settings_carry_location_defaults`

Base: `8fa9b4d8` (slice 104 head). Branch: `feat/games-classes-improve-slice105`.
Worktree: `~/workspace/nomorals-2.0-gc-s105`. Verified clean at start
(`git status --porcelain` empty, `git rev-parse HEAD` = 8fa9b4d8).
Scratch/logs: `~/workspace/cap-sweep-scratch/s105/`
(`baseline-5file.log`, `after-5file.log`, `after-fix17-reversed.log`,
`doctor.log`, `fix17-reversed.txt`).

All runs from inside the worktree with `PYTHONPATH=<worktree>` and
`TMPDIR=~/workspace/cap-sweep-scratch/s105/tmp`, using
`~/.venv-s10/bin/python`; `nomorals.__file__` verified as the worktree
copy (`.../nomorals-2.0-gc-s105/nomorals/__init__.py`) before trusting
any result.

## The leftover (slice 99)

> "`test_fix17_weaknesses.py::test_3_settings_carry_location_defaults` |
> DIFFERENT cause: `Settings().location.home_place` is `""`
> (`nomorals/core/config.py:1572` default), test expects
> `"Lagos, Nigeria"` (`:294`). The default the test pins is no longer
> carried by the config."

## Diagnosis: the test side was wrong — no regression, no missing default

### 1. The test (read whole, `tests/test_fix17_weaknesses.py:290-295`)

```python
def test_3_settings_carry_location_defaults():
    from nomorals.core.config import Settings

    s = Settings()
    assert s.location.home_place == "Lagos, Nigeria"
    assert s.location.work_place == ""
```

It asserts a bare `Settings()` carries `"Lagos, Nigeria"` as the
default `home_place`. Note the section it sits in (§3, "weather places
from settings"): the two sibling tests just above it use
`"Lagos, Nigeria"` / `"Abuja"` only as *fixture data* in a
`SimpleNamespace` fed to `WeatherAdapter` — they prove derivation from
an explicitly configured settings tree, never a default. The failing
test copied a fixture value into a default assertion.

### 2. The default (`nomorals/core/config.py:1559-1574`)

```python
@dataclass
class LocationSettings:
    """Where the owner is — weather places + locale. ...
    Env: NM_PLACES (comma-separated), NM_HOME_PLACE, NM_WORK_PLACE,
    NM_LOCALE. These keys were documented in `.env.example` ... but
    mapped to nothing — a user's setting was silently ignored ..."""
    places: list = field(default_factory=list)
    home_place: str = ""
    work_place: str = ""
    locale: str = ""
```

`""` is the deliberate unset default: bare `Settings()` reads no env
at all (pure dataclass defaults; env layering lives in
`load_settings`, `config.py:3983`, precedence defaults → `.env` →
profile → TOML → env vars). `places_from_settings`
(`nomorals/agency/adapters.py:473-508`) "returns [] when nothing is
configured" and "never fabricates a place", so an unset default yields
no weather places and the caller falls through to the next source.
No profile preset sets `location` (`PROFILES`, `config.py:2021-2045`,
touches only concurrency/memory/training/tools/backup). No settings
migration populates `home_place` (repo-wide grep: only the config
default, the `_ENV_MAP` entry, the adapters reader, and two test
files mention it).

### 3. Git history — the test was born contradicting production

- `git log -S "Lagos"` on `nomorals/core/config.py`: **zero commits** —
  the string never appeared in the config file in any reachable
  history (172 commits; this clone's root is `e6a9545e`).
- `git blame` on both sides: the test lines (290–295) **and** the
  `LocationSettings` dataclass with `home_place: str = ""` were
  introduced in the **same commit**, `e6a9545e` (Dec 8 2026, "Arbitration
  rule (3)...", the user's own commit), which also added the
  `"NM_HOME_PLACE": "location.home_place"` `_ENV_MAP` entry
  (`config.py:2504`). The assertion could never have passed against
  the `Settings()` it was written alongside — so this is not a
  regression where a `"Lagos, Nigeria"` default was dropped; the
  default was `""` from the day the setting existed.
- Where did `"Lagos, Nigeria"` come from? `.env.example:11`:
  `NM_HOME_PLACE=Lagos, Nigeria  # geographic home place ...` — the
  **sample value for the env var**, not a default. The test mistook the
  example for the default. (The user's Nigerian context elsewhere —
  NIN, Afrobeats, `NM_LOCALE=ng` in the same example file — is
  consistent with Lagos as an *example*, but no repo evidence makes it
  a global default, and a hardcoded personal location as a default
  would be wrong for other users; the timezone is America/Denver.
  Decided from repo evidence only.)

### 4. Other evidence — the contract is env-driven, default unset

| Evidence | What it pins |
|---|---|
| `tests/test_startup_pass43.py:135-145` (`test_location_keys`) | `load_settings(env={"NM_HOME_PLACE": "Gunnison", ...})` → `home_place == "Gunnison"`; `env_var_path("NM_HOME_PLACE") == "location.home_place"`. Env-driven, no default city. |
| `tests/test_startup_pass43.py:147-153` (`test_location_reaches_weather_places`) | Env-loaded home/places reach `places_from_settings`. |
| `nomorals/agency/adapters.py:473-508` | Reader returns `[]` when nothing is configured; never fabricates a place. |
| `.env.example:11-14` | `NM_HOME_PLACE=Lagos, Nigeria` is a sample; `NM_WORK_PLACE` / `NM_PLACES` samples are empty; `NM_LOCALE=ng`. |
| Repo-wide grep for `home_place` | Only: config default + `_ENV_MAP`, adapters reader, `test_fix17_weaknesses.py` (fixtures + this test), `test_startup_pass43.py` (env-driven pin). No other test pins a Lagos default; no production reader falls back to a city when `""`. |

**Decision: fix the test, not production.** The evidence is not
ambiguous — the `""` default is deliberate and was never anything
else, the test's expectation has no production counterpart, and the
env-driven contract is pinned independently by pass 43. Changing the
default to `"Lagos, Nigeria"` would hardcode one operator's city as a
global default and contradict `places_from_settings`' "never
fabricates a place" contract.

## What changed (test only — production untouched)

`tests/test_fix17_weaknesses.py::test_3_settings_carry_location_defaults`
re-pinned to the real contract, keeping its name and intent ("settings
carry location defaults") and keeping the Lagos/Abuja values as
*configured* values rather than defaults:

```python
def test_3_settings_carry_location_defaults():
    # Slice 105: the test side was wrong, not the default. "Lagos, Nigeria"
    # is the *sample* value in .env.example for NM_HOME_PLACE, never a
    # default: LocationSettings (config.py) ships home_place / work_place /
    # locale unset (""), places empty, and "Lagos" never appeared in the
    # config history — this assertion was born in the same commit as the
    # "" default and could never have passed against a bare Settings().
    # The real contract: bare defaults are unset (places_from_settings
    # fabricates nothing), and a home/work place set through the
    # documented env keys carries through to the weather places
    # derivation.
    from nomorals.agency.adapters import places_from_settings
    from nomorals.core.config import Settings, load_settings

    s = Settings()
    assert s.location.home_place == ""
    assert s.location.work_place == ""
    assert s.location.places == []
    assert s.location.locale == ""
    assert places_from_settings(s) == []

    configured = load_settings(env={
        "NM_HOME_PLACE": "Lagos, Nigeria",
        "NM_WORK_PLACE": "Abuja",
    })
    assert configured.location.home_place == "Lagos, Nigeria"
    assert configured.location.work_place == "Abuja"
    assert places_from_settings(configured) == ["Lagos, Nigeria", "Abuja"]
```

The `load_settings(env={...})` pattern mirrors
`test_startup_pass43.py::test_location_keys`. `git diff --stat`: 1 file,
24 insertions, 2 deletions, test file only — no production change, so
the new test pins already-correct behaviour (it passes against the
unchanged base production code).

## Verification

Fail-on-base (pristine base, before editing): the old test failed as
recorded — `AssertionError: assert '' == 'Lagos, Nigeria'`
(`tests/test_fix17_weaknesses.py:294`). The new test passes on the
same production code (single-test run: `.`).

Before/after, 5-file set
(`test_fix17_weaknesses.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_layering.py`) — measured from the pytest progress lines in
`baseline-5file.log` / `after-5file.log` (the `-q` runs printed no
final counts line, so counts were tallied from the progress markers;
134 markers in both runs):

| | Before (base `8fa9b4d8`) | After |
|---|---|---|
| Total | 134 | 134 |
| Passed | 129 | **130** |
| Failed | 5 | **4** |

Before failures (5):

- `tests/test_fix17_weaknesses.py::test_3_settings_carry_location_defaults` ← fixed here
- `tests/test_fix17_weaknesses.py::test_9_boomplay_search_live` (leftover, live site)
- `tests/test_fix17_weaknesses.py::test_16_layering_green` (leftover)
- `tests/test_layering.py::TestLayering::test_dynamic_imports_are_frozen` (leftover)
- `tests/test_layering.py::TestLayering::test_no_upward_imports` (leftover)

After failures (4): exactly the four leftovers above — the failure
count dropped by exactly 1, zero new failures, failure-name lists
diffed (not just counts). Per-file after: proactive 49/49, authority
19/19, batchb 11/11, fix17 45/47, layering 6/8 (unchanged from base
except fix17 gaining the one fixed test).

Reverse order: `test_fix17_weaknesses.py` run with its 47 tests in
reversed collection order — **45 passed, 2 failed** (only the
boomplay-live and layering-green leftovers); `test_3` passes in
reverse order too. Note: the first reverse attempt collected zero IDs
(`--collect-only -q` prints per-file counts, not node IDs), so the
empty arg list started a whole-suite run; it was killed immediately
(SIGTERM) before it did anything, `git status` confirmed no stray
files, and the run was redone from a verified 47-line reversed ID
list. No full-suite run was performed (suite-green was abandoned by
the user Dec 14).

Ruff on the touched file: **12 errors before, 12 errors after**
(pre-existing import-sorting issues, untouched; the edit adds none).
The new test uses function-local imports, matching the file's existing
style for this test.

Boot check: `python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s105/doctor-home`), first attempt,
**exit 0 in ~232 s** (log `doctor.log`). Doctor is a health report, not
a boot: it prints `NoMorals Core 0.1.0 profile=workstation`, DB schema
v0 (96 pending, read-only), disk ok — and does **not** print
"Devon: ready", so no ready claim is made. The 8 ✗ rungs are all
"not provisioned on this machine yet — provisions on demand"
(php-web, temurin-jdk, ghidra-headless, unblob, binwalk, tshark,
frida, gdb); no tracebacks; the only warning is the expected
no-`NM_LLM_PROVIDER` scripted-mock-provider notice. No retry needed.

## Leftovers (not touched — out of scope for this slice)

- `test_9_boomplay_search_live` — live site, still failing before and after.
- `test_16_layering_green` / 81 upward-import violations / 6 dynamic
  imports (`test_layering.py::test_no_upward_imports`,
  `test_dynamic_imports_are_frozen`) — still failing before and after.
- `tests/test_world_prosperity.py` coin-regex mismatch — untouched.
