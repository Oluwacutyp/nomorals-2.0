# Caps sweep — slice 200: HF hub cache + pywhispercpp probe mirror the libraries exactly

## What this slice did

Slice 199 proved three detection divergences between
`nomorals/tools/models_provision.py` and the third-party libraries
whose caches the detection is supposed to mirror, plus a fourth
(stale pywhispercpp probe value), and left all four open as
detection-accuracy follow-ups — explicitly NOT a home move (slice
199 closed that: both sites stay third-party defaults). This slice
fixes exactly those four divergences, detection-only, in the one
file:

1. `_hf_hub_dir()` appended `/hub` to a non-`hub`-suffixed
   `HF_HUB_CACHE` (the library uses the value verbatim).
2. `_hf_hub_dir()` ignored `XDG_CACHE_HOME` (library:
   `HF_HOME` env, else `$XDG_CACHE_HOME/huggingface`, else
   `~/.cache/huggingface`).
3. `_hf_hub_dir()` ignored the legacy `HUGGINGFACE_HUB_CACHE`
   (the installed library still honours it as the fallback for
   `HF_HUB_CACHE` — verified, not assumed).
4. `_detect_whisper_cpp()` probed `~/.cache/pywhispercpp/models/*.bin`,
   but pywhispercpp 1.5.1's `MODELS_DIR` is
   `~/.local/share/pywhispercpp/models` — the probe missed models
   a current `Model('base')` downloads.

The fix mirrors each library's resolution exactly (see Contracts),
changes no download destination, sets no env var, touches no
backend, and moves nothing under `NM_HOME`. Twelve new pin tests
prove the four fixes (8 of them fail on base) and freeze the
mirrored contract. The guard inventory stays **23 names /
18 modules** (slice 197) — no lazy constant is added, nothing is
import-time — and its 4 tests pass as-is. No other queue item
touched.

Worktree `~/workspace/nomorals-2.0-gc-s200`, base `de1de863`
(slice 199 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and
pytest run). `TMPDIR=~/workspace/cap-sweep-scratch/s200/tmp`.
All probes and pytest runs used a sacrificial `HOME` plus an
isolated `NM_HOME` where noted; the real `~/.nomorals` and
`~/.devon` were snapshotted before/after (see Real-home note
below).

## Method

1. Re-read the installed libraries' own resolution instead of
   trusting slice 199's notes: `huggingface_hub` 2.7.0
   `constants.py` in both venvs that carry it on this box
   (`~/workspace/nm-test-venv/` and `~/workspace/suite-runs/venv/`;
   the resolution blocks are identical — the two copies differ
   only by one unrelated line, `HUGGINGFACE_HEADER_X_FILE_MODE`),
   and platformdirs 4.14.10 (`suite-runs/venv`, the only venv
   here that has it) for the `user_data_dir` / `XDG_DATA_HOME`
   handling behind pywhispercpp's `MODELS_DIR`. pywhispercpp
   itself is installed in no venv on this box, so it is not
   importable in the runtime env — the probe degrades gracefully
   by design (see Fix). Slice 199's pywhispercpp 1.5.1 sdist
   evidence excerpt was re-used, not re-fetched:
   `~/workspace/cap-sweep-scratch/s199/
   pywhispercpp_models_dir_evidence.txt`.
2. Reproduced at base with a probe (scratch, not a test edit):
   sacrificial `HOME` + isolated `NM_HOME`, driving
   `_hf_hub_dir()`, `_hub_weights()` and `_detect_whisper_cpp()`
   with fake (sparse) weight files, plus a subprocess in
   `nm-test-venv` that prints the installed `huggingface_hub`'s
   own `HF_HOME` / `HF_HUB_CACHE` under the same env, so each leg
   shows code-vs-library side by side. No downloads, no network,
   no cache writes outside sacrificial dirs.
3. Wrote the pin tests FIRST (`tests/
   test_models_provision_hf_cache_slice200.py`, 12 tests) and
   proved 8 of them FAIL on base (the other 4 are regression pins
   that already passed — see Probe evidence).
4. Fixed the production code (detection only), re-ran probes and
   pins, then ran the models-provision neighbour tests (3× plain +
   1× isolated), the standard 9-file neighbour set, ruff, the
   census regen, and doctor.

## Contracts re-verified from installed sources

### huggingface_hub 2.7.0 — `constants.py:160-190` (nm-test-venv; suite-runs/venv :159-189, same block)

```python
default_home = os.path.join(os.path.expanduser("~"), ".cache")
HF_HOME = os.path.expandvars(
    os.path.expanduser(
        os.getenv(
            "HF_HOME",
            os.path.join(os.getenv("XDG_CACHE_HOME", default_home), "huggingface"),
        )
    )
)
default_cache_path = os.path.join(HF_HOME, "hub")
# Legacy env variables
HUGGINGFACE_HUB_CACHE = os.getenv("HUGGINGFACE_HUB_CACHE", default_cache_path)
# New env variables
HF_HUB_CACHE = os.path.expandvars(
    os.path.expanduser(
        os.getenv("HF_HUB_CACHE", HUGGINGFACE_HUB_CACHE)
    )
)
```

Precedence, exactly: `HF_HUB_CACHE` (verbatim) >
`HUGGINGFACE_HUB_CACHE` (verbatim) > `$HF_HOME/hub`, where
`HF_HOME` = env, else `$XDG_CACHE_HOME/huggingface`, else
`~/.cache/huggingface`. The legacy var IS honoured by the
installed library — as the fallback for `HF_HUB_CACHE` — so fix
(3) mirrors a real contract, not an invented one. The unset
default is byte-identical to what `_hf_hub_dir()` already
returned (slice 199's finding stands).

### pywhispercpp 1.5.1 — `MODELS_DIR` (sdist `constants.py`)

`MODELS_DIR = Path(user_data_dir('pywhispercpp')) / 'models'`.
platformdirs 4.14.10 (`suite-runs/venv`, `platformdirs/_xdg.py:30-33`
`XDGMixin.user_data_dir` + `:197-199` `xdg_dir`): the `XDG_DATA_HOME`
value counts only if absolute (`posixpath.isabs`), else the
platform default `~/.local/share` applies. Verified live:
`user_data_dir('pywhispercpp')` → `/tmp/xdgdata/pywhispercpp`
with `XDG_DATA_HOME=/tmp/xdgdata`, else
`/home/hatch/.local/share/pywhispercpp`. pywhispercpp is
installed nowhere on this box, so `MODELS_DIR` is not
importable in the runtime env (`.venv-s10` has neither
pywhispercpp nor platformdirs) — the probe resolves the same
way manually and only imports `MODELS_DIR` when the library
is importable.

## Probe evidence

Probe `~/workspace/cap-sweep-scratch/s200/probe.py`
(`probe_base_*.txt` / `probe_after_*.txt`). Sacrificial `HOME` +
isolated `NM_HOME`; `nomorals.__file__` verified as the worktree
copy on every leg. One quirk, same as slice 199's doctor: the
`~` in the probe's library-subprocess path expanded against the
sacrificial `HOME` on the first run, so the path was made
absolute and the legs re-run — the code-side results were
identical in both runs.

### HF legs — code vs installed library, before / after

| Case | Base: code | Base: library | After: code |
|---|---|---|---|
| No HF env | `<sac-HOME>/.cache/huggingface/hub` | same | same — **agree** |
| `HF_HUB_CACHE=<...>/mycache` | `<...>/mycache/hub` | `<...>/mycache` | `<...>/mycache` — **agree** |
| `XDG_CACHE_HOME=<...>` (no HF vars) | `<sac-HOME>/.cache/huggingface/hub` | `<...>/huggingface/hub` | `<...>/huggingface/hub` — **agree** |
| `HUGGINGFACE_HUB_CACHE=<...>/legacy` | `<sac-HOME>/.cache/huggingface/hub` | `<...>/legacy` | `<...>/legacy` — **agree** |

### Whisper legs — `_detect_whisper_cpp()` (stub pywhispercpp), before / after

| Case | Base | After |
|---|---|---|
| Fake `.bin` under `~/.local/share/pywhispercpp/models/` | `False` — **missed** | `True` |
| Fake `.bin` under `~/.cache/pywhispercpp/models/` | `True` | `True` (old-path fallback) |
| Fake `.bin` under `$XDG_DATA_HOME/pywhispercpp/models/` | — (not probed at base) | `True` |

## The fix

`nomorals/tools/models_provision.py` only — detection logic,
no behaviour change to downloads, no env mutation:

- `_hf_hub_dir()` (:430-454) now mirrors the library verbatim:
  `HF_HUB_CACHE` first, then legacy `HUGGINGFACE_HUB_CACHE`
  (both `expanduser` + `expandvars`, as the library applies),
  then `$HF_HOME/hub` with `HF_HOME` from the env else
  `$XDG_CACHE_HOME/huggingface` else `~/.cache/huggingface`.
  One deliberate, documented deviation: an empty env value
  counts as unset here, as everywhere in this file — the library
  would join an empty `XDG_CACHE_HOME` into a relative
  `huggingface/hub`, which is not a contract worth mirroring.
- New `_pywhispercpp_models_dirs()` (:541-572): candidate dirs,
  newest first — the library's own `MODELS_DIR` imported from
  `pywhispercpp.constants` when importable (guarded; the
  import fails in this runtime env because pywhispercpp is not
  installed, and then the manual resolution applies), else
  `$XDG_DATA_HOME/pywhispercpp/models` (absolute value only,
  mirroring platformdirs' `xdg_dir`) else
  `~/.local/share/pywhispercpp/models`, plus the old
  `~/.cache/pywhispercpp/models` as a fallback, de-duplicated.
- `_detect_whisper_cpp()` (:575-585) now returns `True` if any
  `.bin` exists in any candidate dir, else falls back to the HF
  hub weights check (`_hub_weights("ggerganov/whisper.cpp",
  10_000_000)`). The hub fallback now applies whenever no `.bin`
  is found in any candidate dir; the old one-liner only tried
  the hub when `~/.cache/pywhispercpp` did not exist at all, so
  an empty models dir previously short-circuited to `False`
  without trying the hub.

## What changed

| File | Change |
|---|---|
| `nomorals/tools/models_provision.py` | `_hf_hub_dir()` mirrors `huggingface_hub` 2.7.0 exactly; new `_pywhispercpp_models_dirs()`; `_detect_whisper_cpp()` probes the library's current `MODELS_DIR` (+ old-dir fallback + hub fallback). +66/−6 lines. |
| `tests/test_models_provision_hf_cache_slice200.py` | New file: 12 pin tests (7 HF, 5 whisper). 8 fail on base, 12/12 pass after. |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,297 → **53,309** (+12 pin tests), test files 2,560 → **2,561** (+1 new test file), total lines 2,263,007 → **2,263,230**, `nomorals/` lines 1,472,181 → **1,472,237** (+56 production), total files 5,867 → **5,868**. Date/branch → 2026-12-19 `feat/games-classes-improve-slice200`. |
| `docs/CAPS_SWEEP_SLICE200.md` | This doc. |

No `.py` file was added or removed between regen and commit
(the new test file was in place before regen ran).

## Before / after

### Pin tests (new file, 12 tests)

| | before (base) | after |
|---|---|---|
| passed / failed | 4 / **8** | **12 / 0** |

The 8 base failures are exactly the four divergences, each
pinned twice over: `HF_HUB_CACHE` verbatim (non-`hub` suffix),
`XDG_CACHE_HOME` fallback, legacy var honoured, legacy beats
`HF_HOME`, legacy loses to `HF_HUB_CACHE`, new models dir
found, `XDG_DATA_HOME` honoured, imported `MODELS_DIR` wins.
The 4 that pass on base are regression pins (hub-suffixed
`HF_HUB_CACHE` still itself, `HF_HOME` beats `XDG_CACHE_HOME`,
old `~/.cache` dir still a fallback, hub fallback when no
`.bin`). Slice 199's 4 pins pass before and after (16/16
together after).

### Neighbour tests for the touched file (9 files + both pin files)

`test_models_provision.py`, `test_gapfix_av_provision.py`,
`test_provisioning_round.py`, `test_chat_jobs.py`,
`test_gpu_migrate.py`, `test_smallmodels_ladder.py`,
`test_trellis.py`, `test_unirig.py`,
`test_lazy_constants_guard.py`, plus
`test_models_provision_hf_cache_slice199.py` and the new
`test_models_provision_hf_cache_slice200.py`.

Before numbers are slice 199's after-runs on the same base
commit `de1de863` — valid here because the production file's
last change predates slice 199 (last touch: slice 48,
`5e584a94`), so the base production code is byte-identical to
slice 199's after-state; the only delta is the 12 new pins.

| | before (slice 199 after-runs, ×3 plain + 1 iso) | after (×3 plain + 1 isolated) |
|---|---|---|
| collected | 201 | **213** (+12 pin tests) |
| passed / failed / skipped | 199 / 2 / 0 (plain) — 198 / 3 / 0 (isolated) | **211 / 2 / 0 (plain ×3) — 210 / 3 / 0 (isolated)** |

The 2 failures are pre-existing at base, same set before and
after: `test_trellis.py` and `test_unirig.py`
`test_models_command_dispatches_*` (`control_models("trellis"/
"unirig")` never calls `provision_models` — a dispatch-wiring
gap, untouched by this slice).

The isolated run's one extra failure is the same
isolated-environment artifact as slice 199, not this slice:
`test_gpu_migrate.py::test_models_ace_note_delegates` —
`_provision_ace_step` returns `'failed'` ("ACE-Step repo
missing … after sync") because the test assumes the ACE-Step
repo already exists under the home and a fresh isolated
`NM_HOME` has none.

### Slice-169 guard test (inside the neighbour runs)

| | before | after |
|---|---|---|
| collected | 4 | 4 |
| passed / failed | **4 / 0** | **4 / 0** (plain and isolated) |

No guard inventory change was needed: this slice adds no lazy
constant.

### Neighbours — standard 9-file set (250 tests, slice 193 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | after (plain) | after (isolated) |
|---|---|---|
| collected | 250 | 250 |
| passed / failed / skipped | **250 / 0 / 1** | **250 / 0 / 1** |
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable) | same |

A regression check on the current tree, run once plain + once
isolated as the brief specified — green apart from the
pre-existing live skip in both modes, identical to slice 199.

### Ruff on touched files (same config, base-blob comparison)

Base blob (`git show de1de863:nomorals/tools/models_provision.py`)
vs after, both checked with the repo config (`pyproject.toml`
`[tool.ruff]`): **9 findings before, 9 after — the identical
set** (F401 `:89`, E402 ×6, I001 ×2; line numbers shift by the
+60 lines added). None of the findings is on a line this slice
touched. The new pin test file: **0 findings**. (An earlier
`--isolated` run on the base blob reported 11 findings under a
different rule set and is not comparable — discarded, re-run
properly; both runs saved as `ruff_base.txt` /
`ruff_after_prod.txt`.)

### Census regen + stale numbers

`regen_census.py` (slice-142 one-step, `regen.txt`): test
functions 53,297 → **53,309** (+12 pin tests), test files 2,560 →
**2,561** (+1 new test file), total files 5,867 → **5,868**,
total lines 2,263,007 → **2,263,230** (+223 counted),
`nomorals/` lines 1,472,181 → **1,472,237** (+56 production).
Pasted into `README.md` (3 spots) and
`docs/SUITE_RUNTIME.md` (date/branch → 2026-12-19
`feat/games-classes-improve-slice200`) in the same commit, and
`tests/test_stale_numbers.py` passes **7/7** after regen
(`stale_after.xml`). No stale figure remains in either doc
(grep for `53,297`, `2,560`, `2,263,007`, `5,867`,
`slice199` returns nothing). No `.py` file was added or removed
between regen and commit.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s200/nm_home_doctor`, absolute
paths throughout — no tilde quirk this time), run from inside
the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s200/tmp`.

- Single attempt (`doctor.log`): exit code **0**, captured
  directly, ~254 s. No retry needed.
- Output: health report, no tracebacks. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 63.3GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–199. The ✗ items are all "not provisioned/installed
  on this machine yet — provisions on demand" items, not failures.
- `HOME` for the doctor run was also isolated
  (`~/workspace/cap-sweep-scratch/s200/doctor_home`), so no
  doctor state touched the real home.

- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s200/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work (8,701 files). The plain
(non-isolated) pytest runs wrote three failure-telemetry files
into the real home — `~/.nomorals/failures/agents.partner.json`,
`~/.nomorals/failures/media.directed.json` and
`~/.nomorals/failures/media.edit_engine.json` (same site as
slices 196/198/199). Per the slice-57 lesson, the three leaked
files were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s200/realhome_leaked/`. Final diff
vs the before snapshot: nothing — the real home is exactly as
it was. Nothing else in the real home moved.

## Leftovers

- The four divergences in this slice are fixed. What remains
  open in this file's detection area: nothing from slice 199's
  list — (1) `HF_HUB_CACHE` verbatim, (2) `XDG_CACHE_HOME`,
  (3) legacy `HUGGINGFACE_HUB_CACHE`, (4) pywhispercpp
  `MODELS_DIR` are all done here.
- Pre-existing, NOT fixed, NOT claimed: the 2 models-provision
  neighbour failures (trellis/unirig `test_models_command_
  dispatches_*` — dispatch wiring), the iso-only
  `test_gpu_migrate::test_models_ace_note_delegates` (assumes
  the ACE-Step repo exists under the home), the commerce organ's
  15-failure set, `test_commitments_household_honest_when_
  unmerged`.
- The slice-199 decision stands unchanged: both sites stay
  third-party defaults, no home move, `NM_HOME` continues to be
  ignored by both sites by design.
- One behaviour nuance worth knowing: `_detect_whisper_cpp()`
  now tries the HF hub fallback whenever no `.bin` is found in
  any candidate dir, where the old one-liner only tried it when
  `~/.cache/pywhispercpp` did not exist. That is strictly more
  correct detection (an empty models dir no longer hides hub
  weights), and it is covered by
  `test_detect_whisper_cpp_hub_fallback_when_no_bin`.
- pywhispercpp is installed nowhere on this box, so the
  import-`MODELS_DIR` branch has only been exercised with a
  stub (`test_detect_whisper_cpp_imported_models_dir`); the
  real-library import path still wants a live check on a box
  where pywhispercpp is actually installed (user's box, at
  `/models` provision time).

## Files changed

- `nomorals/tools/models_provision.py` — the fix (detection only).
- `tests/test_models_provision_hf_cache_slice200.py` — new, 12 pin tests.
- `README.md`, `docs/SUITE_RUNTIME.md` — census regen.
- `docs/CAPS_SWEEP_SLICE200.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s200/` —
  `probe.py` / `probe.sh` + `probe_base_*.txt` /
  `probe_after_*.txt` (7 HF/whisper legs, code-vs-library),
  `pins_base.xml` (12: 4/8 fail-on-base) + `pins_after.xml`
  (16/16 with the slice-199 pins),
  `neighbours_after_{1,2,3}.txt/.xml` (213: 211/2/0 ×3) +
  `neighbours_after_iso.txt/.xml` (213: 210/3/0),
  `neighbours9_after.txt/.xml` (250: 250/0/1) +
  `neighbours9_after_iso.txt/.xml` (250: 250/0/1),
  `ruff_base.txt` / `ruff_after_prod.txt` / `ruff_after.txt`
  (9 before, 9 after, same set; new test file 0),
  `stale_after.xml` (7/7), `regen.txt` (live census numbers),
  `doctor.log` (exit 0, ~254 s, 14 ✓ / 8 ✗),
  `nm_home_doctor/` + `doctor_home/` (isolated doctor homes),
  `iso_home/` + `iso_nmhome/` (isolated pytest homes),
  `fakehome/` + `nmhome/` + `hfcache/` + `xdgcache/` + `xdgdata/`
  (sacrificial probe homes), `stub_pkgs/` (fake pywhispercpp
  for the probe), `models_provision_base.py` (base blob for the
  ruff comparison), `realhome_before.txt` /
  `realhome_after.txt` / `realhome_final.txt` (real-home
  snapshots) + `realhome_leaked/` (the three moved telemetry
  files), `run_tests.sh` (the neighbour runner), `tmp/`
  (pytest TMPDIR).
