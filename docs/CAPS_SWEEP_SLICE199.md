# Caps sweep — slice 199: the HF hub cache stays a third-party default (closed leftover)

## What this slice did

The queue named the last `nomorals/tools/` home leftover from the
slice-196 census: `nomorals/tools/models_provision.py:435` (the HF
hub cache) and `:514` (the pywhispercpp detection probe). This slice
IS the decision, made on evidence — and the evidence says **do not
move either site**. Both are read-only mirrors of third-party
libraries' own cache defaults, not nomorals-home defaults: the
weights are downloaded by the backends' own warm loads, which
resolve their caches through the third-party libraries themselves,
and the two sites exist only so detection agrees with where the
weights really land. Moving either mirror under `NM_HOME` would
desync detection from the real cache — every provisioned model
would read "not installed" forever (or, for `:514`, the probe
would look where the library never writes).

So: **no production change**. What this slice delivers instead is
the closed decision with its evidence, four decision-pin tests
that freeze the two sites' resolution (so a later slice does not
"fix" them into the home seam), the census regen for the new
tests, and this doc. The guard inventory stays **23 names /
18 modules** (slice 197) — no lazy constant is added, nothing is
import-time — and its 4 tests pass as-is. No other queue item
touched.

Worktree `~/workspace/nomorals-2.0-gc-s199`, base `850e182a`
(slice 198 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and
pytest run). `TMPDIR=~/workspace/cap-sweep-scratch/s199/tmp`.
All probes and pytest runs used a sacrificial `HOME` plus an
isolated `NM_HOME` where noted; the real `~/.nomorals` and
`~/.devon` were snapshotted before/after and are restored (see
Real-home note below).

## Method

1. Read `docs/CAPS_SWEEP_SLICE198.md` and
   `docs/CAPS_SWEEP_SLICE196.md` and followed the home-seam
   decision pattern (move only on evidence: no old-path reader,
   same state), then censused the two sites, every reader/writer
   of the cache path in code/tests/docs/scripts, whether
   `HF_HOME`/`HF_HUB_CACHE` is honoured anywhere, whether any
   other tool or the models command shares this cache, and what
   `huggingface_hub` and `pywhispercpp` do by default (read the
   libraries' own resolution: `huggingface_hub` 2.7.0 IS installed
   in two other venvs on this box, so its `constants.py` was read
   directly; `pywhispercpp` is installed nowhere on the box, so
   its 1.5.1 sdist was fetched from PyPI (source read from the
   pip temp dir, evidence excerpt saved in scratch, temp dir
   since cleaned) — see Decision, including one proven
   version-drift finding on the `:514` probe value.
2. Reproduced at base with a probe (scratch, not a test edit):
   `NM_HOME` set to a fresh tmp dir, `HOME` to a sacrificial tmp
   dir, plus `HF_HOME` / `HF_HUB_CACHE` legs, driving
   `_hf_hub_dir()`, `_hub_weights()` and `_detect_whisper_cpp()`
   with fake (sparse) weight files planted under the sac-HOME
   cache and under `NM_HOME` in turn. No downloads, no network,
   no cache writes outside sacrificial dirs.
3. Wrote the decision-pin tests (one new test file, 4 pins).
   They pass on base AND after — there is no production change
   to fail against — so no fail-on-base check applies; the pins
   exist to freeze the decision, not to drive a fix.
4. Ran the models-provision neighbour tests (3× plain + 1×
   isolated), the standard 9-file neighbour set, ruff, the
   census regen, and doctor.

## Census — the two sites + HF env handling + models-command dependency + every old-path reader

### The sites

| Site | What it is | What it stores / checks | Verdict |
|---|---|---|---|
| `tools/models_provision.py:430-435` `_hf_hub_dir()` | `HF_HUB_CACHE` or `HF_HOME` first, else `Path.home() / ".cache" / "huggingface" / "hub"` | Nothing — it returns a path. Its only caller is `_hub_weights()` (`:438-439`), which checks whether a repo's weights exist under `<hub>/models--<repo>/…` | **STAYS** — a read-only mirror of `huggingface_hub`'s own default (see Decision) |
| `tools/models_provision.py:513-514` `_detect_whisper_cpp()` | If `~/.cache/pywhispercpp` exists, glob `~/.cache/pywhispercpp/models/*.bin`; else fall back to `_hub_weights("ggerganov/whisper.cpp", 10_000_000)` | Detection probe: does a whisper.cpp `.bin` exist where pywhispercpp puts it (or, failing that, in the HF hub cache) | **STAYS** — a read-only mirror of pywhispercpp's own `MODELS_DIR`. PROVEN STALE for current pywhispercpp (see Decision): 1.5.1's `MODELS_DIR` is `~/.local/share/pywhispercpp/models`, not `~/.cache/…` — a detection-accuracy bug, not a home move |

### HF env handling — already honoured, and only here

Repo-wide grep for `HF_HUB_CACHE` / `HF_HOME` across `nomorals/`,
`tests/`, `scripts/`, `docs/` finds exactly one code site:
`models_provision.py:431`. No other module, script, or startup
path sets or reads either variable; nothing in the repo sets
`HF_HOME` to point at `NM_HOME`. The precedence in `_hf_hub_dir()`
is: explicit `HF_HUB_CACHE` > explicit `HF_HOME` (as `<HF_HOME>/hub`,
unless the value already ends in `hub`) > the third-party default
`~/.cache/huggingface/hub`. `NM_HOME` is never consulted — and
must not be, because the path has to agree with `huggingface_hub`
itself, which never consults `NM_HOME` either.

Two pre-existing divergences from `huggingface_hub`'s own
contract, found during the census and **left as-is** (not this
slice's home-seam decision, not fixed here):

- `HF_HUB_CACHE` is the cache dir itself in `huggingface_hub`
  (installed 2.7.0 `constants.py:178-190`: `HF_HUB_CACHE =
  os.getenv("HF_HUB_CACHE", HUGGINGFACE_HUB_CACHE)`, used
  verbatim), but `_hf_hub_dir()` appends `/hub` unless the value
  already ends in `hub` (probe leg 3b) — so a user who sets
  `HF_HUB_CACHE=/x/mycache` gets detection looking in
  `/x/mycache/hub` while the library writes to `/x/mycache`.
- `huggingface_hub` honours `XDG_CACHE_HOME` when `HF_HOME` is
  unset (installed 2.7.0 `constants.py:160-169`: default home is
  `$XDG_CACHE_HOME/huggingface`, else `~/.cache/huggingface`);
  `_hf_hub_dir()` never consults it. It also never consults
  the legacy `HUGGINGFACE_HUB_CACHE`, which the library still
  honours as the fallback for `HF_HUB_CACHE`.

All three are detection-accuracy bugs, not home-seam issues; see
Leftovers.

### The models command — who writes the cache, and where

The `/models` command (`provision_models`, `models_provision.py:2149`)
provisions each engine in `_provision_engine` (`:822-844`): pip
install the package, then run the backend's own warm-load snippet
in a subprocess (`_run([sys.executable, "-c", warm])`), then verify
the import. The warm loads are the install — they download the
weights:

| Engine | Warm load (`_ENGINE_INSTALL`, `:226-286`) | Who resolves the cache |
|---|---|---|
| faster-whisper | `WhisperModel(...)` | `faster-whisper` → `huggingface_hub` default cache |
| whisperx | `whisperx.load_model('base', …)` | `whisperx` → `huggingface_hub` default cache |
| whisper-cpp | `Model('base')` | `pywhispercpp` → its own `MODELS_DIR` (`~/.cache/pywhispercpp/models`) |
| chatterbox / kokoro / f5tts / parakeet | their own `load` calls | each library → `huggingface_hub` default cache |

No `snapshot_download` / `hf_hub_download` / `cache_dir` call
exists anywhere in `models_provision.py` (the file's only
`huggingface_hub` touch is the import check at `:855-858`,
which installs the package so a voice fetch can use it). The
models command never passes a cache location to any library and
never sets `HF_HOME`/`HF_HUB_CACHE` — so the weights land
wherever the third-party libraries put them by default, and
`_hf_hub_dir()` / `:514` must keep pointing at exactly those
places or detection lies.

The HF cache is also **shared across tools and users of the
libraries**, not owned by the models command:

- `nomorals/llm/download.py:299-304` (`_download_via_hub`) and
  `nomorals/voice/fetch.py:334,398,417` (`hf_hub_download` /
  `snapshot_download`) call `huggingface_hub` with no
  `cache_dir` — the library's default cache is only a staging
  area; the fetched files are then moved/renamed to the
  caller-chosen destination (e.g. `voice/fetch.py`'s
  `default_cache_dir`, which already lives under
  `nm_path("voice_models", …)` — the NM_HOME-owned side is the
  *destination*, not the HF cache).
- `nomorals/media_edit/avatar.py:819-820` and
  `nomorals/media/directed/kaggle_kernel/render.py:296-312`
  likewise call the hub with no cache override.
- The real home on this VM already carries a populated shared
  cache: `~/.cache/huggingface/hub` (+ `xet`) exists — written
  by the libraries themselves, read by every tool above.

### Every old-path reader — the shared-cache dependency

| Reader / dependency | Verdict |
|---|---|
| No code reader of a *nomorals-owned* HF path exists, because there is none: the only in-repo references to the cache path are `_hf_hub_dir()` itself and its one caller `_hub_weights()` (grep: no other module imports either name). | **No nomorals reader** |
| The readers that matter are the third-party libraries: `huggingface_hub` (via every warm load and every `hf_hub_download`/`snapshot_download` call site above) and `pywhispercpp` (via `Model('base')`) resolve the cache from their own defaults/env. They cannot see `NM_HOME`, and no code in the repo tells them to. | **Blocking dependency — third-party contract** |
| No test pins either path (`grep` over `test_models_provision.py`, `test_gapfix_av_provision.py`, `test_chat_jobs.py`, `test_provisioning_round.py`: no `_hf_hub_dir` / `_hub_weights` / `_detect_whisper_cpp` occurrence). The new decision pins in this slice are the first coverage. | **No test reader** |
| No docs reader: no mention of the HF cache path in `README.md`, `docs/SUITE_RUNTIME.md`, or `.env.example`. | **No docs reader** |

## THE DECISION — do not move, on this evidence

**Neither site moves under `NM_HOME`.** The slice-198 bar was:
move only on evidence of no old-path reader and the same state.
Here the evidence points the other way, on both counts:

1. **The paths are not nomorals-home defaults at all — they are
   third-party cache defaults that detection must mirror.**
   `huggingface_hub`'s own resolution, read from the installed
   2.7.0 source on this box
   (`~/workspace/nm-test-venv/lib/python3.12/site-packages/huggingface_hub/constants.py:160-190`,
   same copy in `~/workspace/suite-runs/venv/`):
   `HF_HOME` is the `HF_HOME` env var, else
   `$XDG_CACHE_HOME/huggingface`, else `~/.cache/huggingface`;
   the default hub cache is `$HF_HOME/hub`; `HF_HUB_CACHE` is
   the env var used verbatim, falling back to the legacy
   `HUGGINGFACE_HUB_CACHE`. The vendor docs say the same
   (huggingface.co environment-variables reference, v0.13.3
   through v1.25.1). `_hf_hub_dir()`'s unset default is
   byte-identical to that contract, and its env legs honour
   the same two variables. The probe proves the mirror is
   exact for the legs that matter (legs 1, 2, 3a).
2. **The writer is the third-party library, not this code.**
   The models command downloads weights only through the
   backends' own warm loads (`_provision_engine`, `:822-844`),
   which pass no cache location; `pywhispercpp`'s `Model('base')`
   downloads into its own `MODELS_DIR` — the library's
   documented default download dir (`download_model` docs:
   "downloads into the default MODELS_DIR"). PROVEN (pywhispercpp
   1.5.1 sdist, `constants.py`):
   `MODELS_DIR = Path(user_data_dir('pywhispercpp')) / 'models'`,
   i.e. `~/.local/share/pywhispercpp/models` on Linux — so the
   probe's `~/.cache/pywhispercpp/models` value is the library's
   OLDER default and the probe is stale for current pywhispercpp
   (evidence: `~/workspace/cap-sweep-scratch/s199/
   pywhispercpp_models_dir_evidence.txt`). That staleness is a
   detection-accuracy bug, recorded in Leftovers — and it does
   not change this decision either way: whether the library's
   default is `~/.cache/…` or `~/.local/share/…`, it is the
   library's location, not the nomorals home, and the probe's job
   is to mirror the library. The HF-backed engines download through
   `huggingface_hub`'s default cache. If `_hf_hub_dir()` moved
   under `NM_HOME`, detection would look where no library ever
   writes: every provisioned model would read "not installed",
   and the next `/models` run would re-download weights it
   already has — into the real HF cache, which detection would
   still not see. The same holds for `:514`: a `.bin`
   downloaded by `Model('base')` lands in the library's
   `MODELS_DIR`, and a probe pointed at `NM_HOME` would never
   find it.
3. **The cache is shared, not per-home.** Other tools
   (`llm/download.py`, `voice/fetch.py`, `media_edit/avatar.py`,
   the kaggle render path) use the same `huggingface_hub`
   default cache with no override, and the real home on this
   VM already holds a populated `~/.cache/huggingface/hub`.
   The NM_HOME-owned side of model storage already exists
   elsewhere (`voice/fetch.py:291-294` `default_cache_dir` →
   `nm_path("voice_models", …)`; `_piper_voice_path` at
   `models_provision.py:538-556` already prefers an
   `nm_path("models", "piper-voices", …)` candidate) — the
   seam owns the *destinations*, the third-party cache is
   staging + shared state.
4. **The probe proves the split is real and current** (legs
   4a/4b, 5a/5b): identical fake weights are *seen* under the
   third-party default and *invisible* under `NM_HOME`. A
   move would not heal a split-brain (as slice 198's did) —
   it would create one, between the writers (libraries) and
   the reader (detection).

**What is NOT done, and the exact consequence.** Nothing is
relocated and nothing is migrated — there is nothing to migrate,
because no nomorals-owned state lives at either path. The HF
cache stays at `~/.cache/huggingface/hub` (or wherever
`HF_HOME`/`HF_HUB_CACHE`/`XDG_CACHE_HOME` point it), and the
pywhispercpp probe stays at `~/.cache/pywhispercpp/models`.
`NM_HOME` continues to be ignored by both sites, by design:
a user who wants the HF cache elsewhere sets `HF_HOME` or
`HF_HUB_CACHE` — the libraries' own contract, which this code
already honours. The two pre-existing divergences from that
contract (`HF_HUB_CACHE` non-`hub` suffix handling,
`XDG_CACHE_HOME` ignored) stay as recorded leftovers, not
fixed here.

## Probe evidence (base)

Probe `~/workspace/cap-sweep-scratch/s199/probe.py`
(`probe.txt`). Sacrificial `HOME` + isolated `NM_HOME`
throughout; `nomorals.__file__` verified as the worktree copy
on every leg. Fake weight files are sparse (`truncate` — no
real bytes); no downloads, no network, no writes outside the
sacrificial dirs.

| Case | Result |
|---|---|
| `_hf_hub_dir()`, NM_HOME set, no HF env | `<sac-HOME>/.cache/huggingface/hub` — **`NM_HOME` ignored**, the `huggingface_hub` default |
| `_hf_hub_dir()`, `HF_HOME` set | `<HF_HOME>/hub` — env wins |
| `_hf_hub_dir()`, `HF_HUB_CACHE=<...>/hub` | `<...>/hub` — itself |
| `_hf_hub_dir()`, `HF_HUB_CACHE=<...>/mycache` | `<...>/mycache/hub` — appends `/hub` (pre-existing divergence from the library contract; leftover, not fixed) |
| `_hf_hub_dir()`, NM_HOME unset | `<sac-HOME>/.cache/huggingface/hub` — identical to the NM_HOME-set leg |
| `_hub_weights("ggerganov/whisper.cpp")`, fake hub layout under sac-HOME cache | `True` |
| `_hub_weights(...)`, same layout under NM_HOME only | `False` |
| `_detect_whisper_cpp()`, stub pywhispercpp + fake `.bin` under sac-HOME `~/.cache/pywhispercpp/models` | `True` |
| `_detect_whisper_cpp()`, same `.bin` under NM_HOME only | `False` |

## Diagnosis — why "no move" is the right shape, not a dodge

- Both sites are function-body resolutions evaluated at call
  time, not module constants: no PEP 562 `__getattr__` would
  have been needed even for a move, and none is added. The
  slice-169 guard inventory is unchanged (23 names / 18
  modules) and its 4 tests pass as-is (inside the neighbour
  runs).
- The slice-194/198 move shape (deliberate location move after
  verifying zero old-path readers) does not apply: the readers
  here are the third-party libraries themselves, and they are
  not "old-path readers" that can be verified away — they are
  the writers, and they resolve the path independently of this
  code. The only way to move the cache under `NM_HOME` would
  be to set `HF_HOME`/`HF_HUB_CACHE` process-wide (or pass
  `cache_dir` at every call site in every tool), which would
  change shared third-party behaviour for every consumer on
  the box — far outside this slice's one-decision scope, and
  against the third-party contract the rest of the system
  relies on.
- The contrast inside this same file proves the seam already
  draws the line in the right place: `_piper_voice_path()`
  (`:538-556`) and `voice/fetch.py`'s `default_cache_dir`
  already store *nomorals-chosen destinations* under
  `nm_path(...)`, while the HF hub cache stays the libraries'
  own. Slice 196 classified `:435`/`:514` as "third-party
  default, not a nomorals-home default" — this slice confirms
  that classification on evidence rather than overturning it.

## What changed

| File | Change |
|---|---|
| `tests/test_models_provision_hf_cache_slice199.py` | New file: 4 decision-pin tests (HF unset default; HF env wins over NM_HOME; hub weights only under the HF cache; whisper-cpp probe only under pywhispercpp's MODELS_DIR). Pass on base and after — no production change in this slice. |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,293 → **53,297** (+4 pin tests), test files 2,559 → **2,560** (+1 new test file), total lines 2,262,900 → **2,263,007**, `nomorals/` lines 1,472,181 → **1,472,181** (unchanged — no production change); total files 5,866 → **5,867**. Date/branch → 2026-12-19 `feat/games-classes-improve-slice199`. |
| `docs/CAPS_SWEEP_SLICE199.md` | This doc. |

No `.py` file was added or removed between regen and commit
(the new test file was in place before regen ran).

## Before / after

### Neighbour tests for the touched file (9 files + pins, 3× plain + 1× isolated)

`test_models_provision.py`, `test_gapfix_av_provision.py`,
`test_provisioning_round.py`, `test_chat_jobs.py`,
`test_gpu_migrate.py`, `test_smallmodels_ladder.py`,
`test_trellis.py`, `test_unirig.py`,
`test_lazy_constants_guard.py`, plus the new
`test_models_provision_hf_cache_slice199.py` in the after runs.

| | before (×3, identical) | after (×3 plain + 1 isolated) |
|---|---|---|
| collected | 197 | **201** (+4 pin tests) |
| passed / failed / skipped | 195 / 2 / 0 | **199 / 2 / 0 (plain) — 198 / 3 / 0 (isolated)** |

The 2 failures are pre-existing at base, same set before and
after (verified by junitxml diff): `test_trellis.py` and
`test_unirig.py` `test_models_command_dispatches_*`
(`control_models("trellis"/"unirig")` never calls
`provision_models` — a dispatch-wiring gap, untouched by this
slice, which makes no production change at all).

The isolated run's one extra failure is an isolated-environment
artifact, not this slice: `test_gpu_migrate.py::
test_models_ace_note_delegates` — `_provision_ace_step` returns
`'failed'` ("ACE-Step repo missing … after sync") because the
test assumes the ACE-Step repo already exists under the home
(`~/.nomorals/ACE-Step-1.5/pyproject.toml` exists in the real
home, so the plain runs pass) and a fresh isolated `NM_HOME`
has none. Proven pre-existing/iso-only: `test_gpu_migrate.py`
alone in iso mode, with the pin file nowhere in the run, fails
identically (`gpu_iso_check.txt` / `.xml`).

One honest note: the first attempt at after-run 3 was killed
mid-run by a service restart at ~35% (no junitxml written;
partial output saved as `neighbours_after_3_killed.txt`); it
was retried once per protocol and the retry completed — both
attempts are reported here.

### Slice-169 guard test (inside the neighbour runs)

| | before | after |
|---|---|---|
| collected | 4 | 4 |
| passed / failed | **4 / 0** | **4 / 0** (plain and isolated) |

No guard inventory change was needed: this slice adds no lazy
constant (no production change at all).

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

No production change exists in this slice, so there is no
before/after delta to measure in this set — it is a regression
check on the current tree, run once plain + once isolated as
the brief specified, and it is green apart from the pre-existing
live skip in both modes.

### Ruff on touched files

One file (the new pin test file — no production file touched,
so no base-blob comparison applies): **0 findings**
(`ruff check` exit 0, `ruff_pins.txt`).

### Census regen + stale numbers

`regen_census.py` (slice-142 one-step, `regen.txt`): test
functions 53,293 → **53,297** (+4 pin tests), test files 2,559 →
**2,560** (+1 new test file), total files 5,866 → **5,867**,
total lines 2,262,900 → **2,263,007** (+107 counted),
`nomorals/` lines 1,472,181 → **1,472,181** (unchanged — no
production change). Pasted into `README.md` (3 spots) and
`docs/SUITE_RUNTIME.md` (date/branch → 2026-12-19
`feat/games-classes-improve-slice199`) in the same commit, and
`tests/test_stale_numbers.py` passes **7/7** after regen
(`stale_after.xml`). No stale figure remains in either doc
(grep for `53,293`, `2,559`, `2,262,900`, `5,866`,
`slice198` returns nothing). No `.py` file was added or removed
between regen and commit.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s199/nm_home_doctor`), run from
inside the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s199/tmp`.

- Single attempt (`doctor.log`): exit code **0**, captured
  directly, ~248 s. No retry needed.
- Output: health report, no tracebacks. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 63.3GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–198. The ✗ items are all "not provisioned/installed
  on this machine yet — provisions on demand" items, not failures.
- One quirk, recorded honestly: the `~` in the `NM_HOME=~/…`
  assignment was expanded against the sacrificial `HOME`, so the
  doctor home actually landed under
  `doctor_home/workspace/cap-sweep-scratch/s199/nm_home_doctor/`
  (cache/data/failures/logs present there) and the pre-created
  `nm_home_doctor/` stayed empty. The home was still fully
  isolated and fresh — only its parent differs.

- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s199/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work (8,699 files). The plain
(non-isolated) pytest runs wrote three failure-telemetry files
into the real home — `~/.nomorals/failures/agents.partner.json`,
`~/.nomorals/failures/media.directed.json` and
`~/.nomorals/failures/media.edit_engine.json` (same site as
slices 196/198). Per the slice-57 lesson, the three leaked files
were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s199/realhome_leaked/`. Final diff
vs the before snapshot: two files only —
`~/.nomorals/shared/claims.db-shm` / `-wal`, SQLite WAL sidecars
of the real home's shared claims DB (mtimes during the plain
neighbour runs; the `-wal` is 0 bytes, no process holds the DB
open now, `PRAGMA integrity_check` on `claims.db` is `ok`).
They are live DB state, not leaked test files, so they were left
exactly where they are — never delete real-home files.
Nothing else in the real home moved.

## Leftovers

- `nomorals/tools/models_provision.py:435` / `:514` — **closed
  as third-party defaults** by this slice's decision. Do not
  re-open as a home-seam move without a change in the
  third-party contract (e.g. `huggingface_hub` gaining an
  NM_HOME-aware resolution, or the models command taking
  ownership of the cache via `HF_HOME`).
- Pre-existing detection divergences from `huggingface_hub`'s
  contract, found in the census, **not fixed here**: (1)
  `_hf_hub_dir()` appends `/hub` to an `HF_HUB_CACHE` value
  that does not already end in `hub`, while the library treats
  `HF_HUB_CACHE` as the cache dir itself (probe leg 3b);
  (2) `_hf_hub_dir()` never consults `XDG_CACHE_HOME`, which
  the library honours when `HF_HOME` is unset; (3)
  `_hf_hub_dir()` never consults the legacy
  `HUGGINGFACE_HUB_CACHE`, which the library still honours as
  the fallback for `HF_HUB_CACHE`. All three would be
  detection-accuracy fixes in their own slice, not home moves.
- PROVEN staleness of the `:514` probe value: the probe checks
  `~/.cache/pywhispercpp/models`, but pywhispercpp 1.5.1's
  `MODELS_DIR` is `Path(user_data_dir('pywhispercpp')) /
  'models'` = `~/.local/share/pywhispercpp/models` on Linux
  (sdist `constants.py`; evidence excerpt in
  `~/workspace/cap-sweep-scratch/s199/
  pywhispercpp_models_dir_evidence.txt`). The probe looks in
  the library's older default and misses models a current
  `Model('base')` downloads — so whisper-cpp detection is
  likely broken for current pywhispercpp even before any home
  question arises. Updating the probe to the library's current
  default (or importing `MODELS_DIR` from the library) is a
  detection-accuracy follow-up, not a home move; it does not
  change this slice's decision.
- The tools/ home census is now complete: with slice 198's
  captcha trio moved and this leftover closed on evidence,
  every genuine home fallback in `nomorals/tools/` honours
  NM_HOME, except the classified third-party defaults recorded
  here (HF cache/probe) and the slice-197 PEP 562 item
  (`sandbox_code.py:41` `SANDBOX_ROOT` — see slice 197 doc).

## Files changed

- `tests/test_models_provision_hf_cache_slice199.py` — new, 4 decision-pin tests.
- `README.md`, `docs/SUITE_RUNTIME.md` — census regen.
- `docs/CAPS_SWEEP_SLICE199.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s199/` —
  `probe.py` / `probe.txt` (base probe, 9 legs),
  `pywhispercpp_models_dir_evidence.txt` (1.5.1 sdist
  `MODELS_DIR` excerpt; the pip temp dir it came from was
  cleaned, `/tmp` back to 2%),
  `pins_after.xml` (pins pass, 4/4),
  `neighbours_before_{1,2,3}.txt/.xml` (197: 195/2/0 ×3) +
  `neighbours_before_{1,2}_failures.txt` (identical 2-name set),
  `neighbours_after_{1,2,3}.txt/.xml` +
  `neighbours_after_{1,2,3}_failures.txt` (201: 199/2/0 ×3) +
  `neighbours_after_3_killed.txt/.log` (first attempt killed
  by a service restart at ~35%; retried once),
  `neighbours_after_iso.txt/.xml` +
  `neighbours_after_iso_failures.txt` (201: 198/3/0 — the
  extra failure is the pre-existing iso-only ACE-Step case),
  `gpu_iso_check.txt/.xml/.log` (test_gpu_migrate alone in iso
  mode, pin file absent — same extra failure, proving it
  pre-existing), `neighbours9_after.txt/.xml` (250: 250/0/1) +
  `neighbours9_after_iso.txt/.xml` (250: 250/0/1),
  `ruff_pins.txt` (0 findings on the new pin file),
  `stale_after.xml` (7/7), `regen.txt` (live census numbers),
  `doctor.log` (exit 0, ~248 s, 14 ✓ / 8 ✗),
  `nm_home_doctor/` (empty — see the doctor tilde quirk) +
  `doctor_home/` (where the doctor home actually landed),
  `iso_home/` + `iso_nmhome/` (isolated pytest homes),
  `fakehome/` + `nmhome/` + `hfhome/` + `hfcache/` (sacrificial
  probe homes), `stub_pkgs/` (fake pywhispercpp for the probe),
  `realhome_before.txt` / `realhome_after_before3.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the three moved telemetry files),
  `run_tests.sh` (the neighbour runner), `tmp/` (pytest TMPDIR).
