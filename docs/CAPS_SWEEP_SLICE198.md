# Caps sweep — slice 198: the captcha XDG trio moves under `nm_path("data", "captcha")`

## What this slice did

The queue named the one decision left open by the slice-196 census:
`nomorals/tools/captcha.py:531,1168,1310` — the three no-settings
fallbacks (`_rate_limit_path` / `_audit_path` / `_budget_path`) that
landed captcha state under the hardcoded `~/.config/nomorals/captcha`
while the same state already landed under `$NM_HOME/data/captcha/…`
whenever a settings object was passed. This slice IS the decision,
made on evidence — and the evidence supports the move, so the trio is
unified under `nm_path("data", "captcha")` (explicit
`NOMORALS_CAPTCHA_DIR` still wins; call-time resolution, so a moved
`NM_HOME` is followed). The old `~/.config/nomorals/captcha` is NOT
migrated — see the decision section for the exact consequence. Eight
new pin tests; no lazy constant was needed (all three sites are
call-time defaults), so the slice-169 guard inventory stays
**23 names / 18 modules** and its 4 tests pass as-is. No other queue
item touched (models_provision.py:435/514 stays a classified
leftover).

Worktree `~/workspace/nomorals-2.0-gc-s198`, base `19ad5f45` (slice
197 head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe and pytest run — one early probe run
did resolve the editable install at `~/workspace/nomorals-2.0` and
was discarded and re-run). `TMPDIR=~/workspace/cap-sweep-scratch/s198/tmp`.
All probes and pytest runs used a sacrificial `HOME` plus an
isolated `NM_HOME` where noted; the real `~/.nomorals` and
`~/.devon` were snapshotted before/after and are restored (see
Real-home note below).

## Method

1. Read `docs/CAPS_SWEEP_SLICE196.md` and
   `docs/CAPS_SWEEP_SLICE197.md` and followed the home-seam fix
   shape, then censused the three sites, every reader/writer of the
   old path in code, tests, docs, scripts, `.env.example` and
   `README.md`, every mention of the XDG dir, and the settings path
   (which key, which code reads it, same files/format or different
   state).
2. Reproduced at base with a probe (scratch, not a test edit):
   `NM_HOME` set to a fresh tmp dir, `HOME` to a sacrificial tmp
   dir, drive each of the three sites with real writes
   (`SolverRateLimiter.record_submit`, `SolveBudget.record_spend`,
   `_audit`), plus the settings leg and the `NOMORALS_CAPTCHA_DIR`
   leg, plus an NM_HOME-unset tail.
3. Wrote the pin tests FIRST (one new test file, 8 pins) and proved
   they FAIL on pristine base (`git archive 19ad5f45`, `base-wt/`,
   only the new test file copied in).
4. Fixed production at the cause, re-ran the probe (before/after +
   NM_HOME-unset tail), the pins, the captcha neighbour tests (3×
   plain + 1× isolated, before and after), the standard 9-file
   neighbour set, ruff, the census regen, and doctor.

## Census — the three sites + the settings path + every old-path reader

### The sites

| Site | Before (base) | What it stores | Verdict |
|---|---|---|---|
| `tools/captcha.py:531` `_rate_limit_path()` | `NOMORALS_CAPTCHA_DIR` or `~/.config/nomorals/captcha/rate_limit.json` | Rate-limit state: submit timestamps (24h window), consecutive failures, hard-cooldown `cooldown_until` — JSON dict, survives restarts | **MOVED** — now `nm_path("data", "captcha", "rate_limit.json")` |
| `tools/captcha.py:1168` `_audit_path()` | Same root, `audit.jsonl` | Solve audit trail: one JSON line per solve (kind, domain, sitekey, backend, outcome) — JSONL, append-only | **MOVED** — now `nm_path("data", "captcha", "audit.jsonl")` |
| `tools/captcha.py:1310` `_budget_path()` | Same root, `budget.json` | Spend ledger: day/month spend, last 200 solves — JSON dict, survives restarts | **MOVED** — now `nm_path("data", "captcha", "budget.json")` |

All three share one mechanism (settings leg first, then explicit
env dir, then the fallback root) and all three fire only when no
settings object is present — or when the settings object's
`resolve` raises, in which case they fall through to the same
fallback (pinned by `tests/test_tools_captcha_failures.py`
`:184,224,262`, which set `NOMORALS_CAPTCHA_DIR` and assert the
fallback equals the settings=None path — those pins still pass
unchanged, since the env leg still wins).

### The settings path — same state, different root

`settings.resolve("data/captcha/rate_limit.json")` etc. resolve
against `settings.home_path` (`nomorals/core/config.py:1909-1912`),
and `settings.home` defaults to `"~/.nomorals"` but `NM_HOME` maps
to `home` (`config.py:2110`), so with a loaded Settings the three
files already landed under `$NM_HOME/data/captcha/`. Same three
filenames, same formats (JSON dict / JSONL / JSON dict), same
logical state — the only difference between the two roots was
whether the caller happened to pass a settings object. That is a
split-brain: `ServiceBackend` (captcha.py:785) builds its limiter
and budget from whatever `settings` it was given (often `None`),
`rate_limiter()` caches one limiter per path, `solve()` audits
with the settings it was given, and `nm captcha status` passes
`context.settings` — so the same solver's cooldowns, ledger and
audit trail could live in two different directories in one process
lifetime depending on the call path. The probe proves it (leg 1 vs
leg 2, below). Unifying the fallback on the settings leg's location
heals the split; it does not relocate anything the settings leg
already wrote.

### Every old-path reader

| Reader | Verdict |
|---|---|
| No code reader anywhere: repo-wide grep for `config/nomorals/captcha` and `.config/nomorals` finds only `captcha.py` itself (the three sites) and the slice-196 doc's classification table. No other module, script, or CLI reads, globs, lists, or enumerates the dir (no `glob`/`iterdir`/`listdir`/`walk` over `~/.config/nomorals` anywhere). | **No reader** |
| No test reader: `tests/test_captcha.py`, `test_pass78_captcha_estate.py`, `test_tools_captcha_failures.py`, `test_tools_sweep.py` all isolate through `NOMORALS_CAPTCHA_DIR` (explicit env dir), never the XDG literal. `test_captcha.py:80` even comments the isolation is so state "never leaks … into the real ~/.config". | **No reader** |
| No docs reader: no mention in `README.md`, `docs/SUITE_RUNTIME.md`, `docs/INFRASTRUCTURE_SPEC.md` (its one `~/.config/nomorals` mention is `chat_modes.json`, a different file), or `.env.example`. The path is undocumented as a user-facing location. | **No reader** |
| No external tooling in the repo: no script, hook, or config file references the dir. Sibling XDG locations exist (`chat_modes.json`, `apkforge`, `voice/cache`, `voice/catalogue`, `voice/services`) but none of them reads the captcha dir. | **No reader** |
| The real home on this VM does contain `~/.config/nomorals/captcha/audit.jsonl` (23,589 bytes, mtime 2026-12-19) — written by plain pytest runs of the captcha tests in this cell (the same leak class slice 196 moved to scratch), not by any documented external consumer. Its existence proves the path was live, not that anything reads it. | **Live but unread** |

## THE DECISION — move, on this evidence

**The trio moves under `nm_path("data", "captcha")`.** The bar the
brief set was: no reader of the old path anywhere, and the settings
path genuinely the same state. Both are proven above — zero readers
in code, tests, docs, scripts, or repo tooling, and the settings
path holds the same three filenames in the same formats. Three
further findings tip a classification slice 196 made on assumption:

- The "deliberate XDG config dir" was not deliberate XDG at all:
  the fallback hardcodes `~/.config` and never consults
  `XDG_CONFIG_HOME`, so it is not an XDG location by any standard
  that honours the spec — it is a hardcoded literal that happens to
  sit under `.config`. Nothing in the tree chose it for XDG
  reasons; `git blame` traces all three sites to the original
  captcha commit (`e6a9545e`, 2026-12-08) with no rationale comment.
- The state is runtime state, not configuration: rate-limit
  timestamps, a spend ledger, and an audit log. Nothing about it is
  user-editable config, and the system's own settings leg already
  stores exactly this state under the data home.
- The split-brain is real and current: settings callers and
  no-settings callers read/write different files for the same
  logical state (probe leg 1 vs leg 2). Leaving the fallback where
  it was would preserve that split for every `settings=None` caller
  (`ServiceBackend` defaults, `solve()` defaults, the slider
  solver's `_limiter_or_default` when its settings is `None`).

**What is NOT migrated, and the exact consequence.** The old
`~/.config/nomorals/captcha` is not migrated (same treatment as
slice 194's `~/data/commerce.json`): existing state there stays
readable via an explicit `NOMORALS_CAPTCHA_DIR` pointing at it.
The one-time consequence for a no-settings caller that had state
there: its rate-limit cooldowns reset (a hard 6h cooldown in force
at the move is forgotten — the solver may submit sooner than the
old cooldown allowed), its spend ledger resets to $0 (the daily /
monthly caps are still enforced going forward, from zero — a
monthly cap already partly spent under the old location could be
over-spent once, by up to one cap, in the migration month), and
its audit trail starts a fresh file (the old `audit.jsonl` is
untouched, just no longer appended to). All three are bounded,
one-time, and self-healing; the caps themselves are unchanged.

## Probe evidence (base vs after)

Base probe `~/workspace/cap-sweep-scratch/s198/probe_before.py`
(`probe_before.txt`, `probe_unset_base.txt`); after probe same
script (`probe_after.txt`, `probe_unset_after.txt`). Sacrificial
`HOME` + isolated `NM_HOME` throughout; `nomorals.__file__`
verified as the worktree copy on every run (one early run resolved
the editable install and was discarded).

| Case | before (base) | after |
|---|---|---|
| `_rate_limit_path(None)`, NM_HOME set | `<sac-HOME>/.config/nomorals/captcha/rate_limit.json` — **`NM_HOME` ignored** | `<NM_HOME>/data/captcha/rate_limit.json` |
| `_audit_path(None)`, NM_HOME set | `<sac-HOME>/.config/nomorals/captcha/audit.jsonl` | `<NM_HOME>/data/captcha/audit.jsonl` |
| `_budget_path(None)`, NM_HOME set | `<sac-HOME>/.config/nomorals/captcha/budget.json` | `<NM_HOME>/data/captcha/budget.json` |
| Real writes (`record_submit`, `record_spend`, `_audit`) | Files created under the sac-HOME XDG dir; nothing under NM_HOME | Files created under `<NM_HOME>/data/captcha/`; **no `.config` dir created** under the sac home |
| Settings leg (`load_settings()` with NM_HOME) | `<NM_HOME>/data/captcha/<file>` — same filenames as the fallback leg, different root (**split-brain**) | **Identical to the no-settings leg** (same three paths) |
| `NOMORALS_CAPTCHA_DIR` set | Wins for all three (`<custom>/<file>`) | **Still wins, unchanged** |
| NM_HOME unset | `<sac-HOME>/.config/nomorals/captcha/<file>` | **`<sac-HOME>/.nomorals/data/captcha/<file>`** — the deliberate move (see Decision) |

Post-import move: the pin `test_nm_home_move_followed` asserts a
moved `NM_HOME` is followed by all three sites (call-time
resolution through `nm_path`).

## Diagnosis — the seam, and why this shape

- All three sites are function-body defaults evaluated at call
  time, not module constants: no PEP 562 `__getattr__` was needed
  and no new lazy constant exists — the fix is `nm_path("data",
  "captcha")` in place of the `os.path.join(os.path.expanduser("~"),
  ".config", "nomorals", "captcha")` literal at each site, with
  `from ..core.paths import nm_path` at module top. The slice-169
  guard inventory is therefore unchanged (23 names / 18 modules)
  and its 4 tests pass as-is.
- `tools/` (L5) importing `core.paths` (L1) is layer-clean, same
  as slices 194–197; `core.paths` imports only `os`/`pathlib`, so
  no cycle.
- Precedence is preserved exactly: settings leg first, then
  explicit `NOMORALS_CAPTCHA_DIR`, then the home fallback. Only
  the fallback root changes, from the XDG literal to the data
  home — the same root the settings leg already used.
- No test re-pin was needed: no existing test froze the old path
  (all isolation goes through `NOMORALS_CAPTCHA_DIR`), and the
  `test_tools_captcha_failures.py` fallback pins assert
  settings=None equals the resolve-failure fallback, which holds
  under either root.

## What changed

| File | Change |
|---|---|
| `nomorals/tools/captcha.py` | The three fallback roots → `str(nm_path("data", "captcha"))`, each with a comment recording the move and the no-migration note; `from ..core.paths import nm_path` at module top. |
| `tests/test_captcha_xdg_slice198.py` | New file: 8 NM_HOME pin tests (one per site; real-writes-under-NM_HOME; explicit-dir-wins; settings/no-settings agreement; NM_HOME-move followed; unset-default-is-data-home). |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,285 → **53,293** (+8 pin tests), test files 2,558 → **2,559** (+1 new test file), total lines 2,262,795 → **2,262,900**, `nomorals/` lines 1,472,180 → **1,472,181**; total files 5,865 → **5,866**. Date/branch → 2026-12-19 `feat/games-classes-improve-slice198`. |
| `docs/CAPS_SWEEP_SLICE198.md` | This doc. |

No `.py` file was added or removed between regen and commit
(the new test file was in place before regen ran).

### The new tests — fail-on-base verified

All eight new tests were run in a pristine base extraction
(`git archive 19ad5f45`, `~/workspace/cap-sweep-scratch/s198/base-wt`,
only the new test file copied in): **7 FAIL there**
(`newtests_base.txt`) and PASS after the fix
(`newtests_after.txt`, exit 0, 8/8). The one pin that passes on
base is `test_explicit_captcha_dir_still_wins` — that leg is
unchanged by the move, as intended. One pin-test bug class was
avoided during verification (not a production bug): the first
ruff pass on the new pin file flagged two unused imports (`os`,
`Path`); both removed, and the pin file is ruff-clean now.

## Before / after

### Neighbour tests for the touched file (12 files + pins, 3× plain + 1× isolated)

`test_captcha.py`, `test_captcha_wiring.py`,
`test_pass78_captcha_estate.py`, `test_pass79_captcha_kinds.py`,
`test_tools_captcha_failures.py`,
`test_tools_captcha_flow_failures.py`, `test_caps_slice22.py`,
`test_step8_captcha.py`, `test_tools_sweep.py`,
`test_browser_challenge_failures.py`,
`test_browser_ocr_solver_failures.py`,
`test_lazy_constants_guard.py`, plus the new
`test_captcha_xdg_slice198.py` in the after runs. (The full
`grep tests for captcha` list is 55 files, most of which only
mention captcha in passing; these 12 are the files that exercise
the captcha module's paths, limiters, budget, audit, and the
slider solver that consumes `rate_limiter`.)

| | before (×3, identical) | after (×3 plain + 1 isolated) |
|---|---|---|
| collected | 302 | **310** (+8 pin tests) |
| passed / failed / skipped | 284 / 17 / 1 | **292 / 17 / 1 (isolated) — 292 / 17 / 0 (plain) — identical failure set** |

The 17 failures are pre-existing at base, same set before and
after (verified by junitxml diff): 13 in `test_captcha.py`
(service-backend solve paths — the sandbox SSRF-blocks
`2captcha.com` and the audio/image solve flows that depend on
it — plus the two `SolverErrorClassTests` cooldown pins that
ride the same service path and the `AuditTests` audit pin) and
4 in `test_tools_sweep.py` `RegistrySweepTests`
(`test_close_name_suggestion`, `test_idempotency_key_replays_result`,
`test_listing_renders_param_names_not_schema_keys`,
`test_type_name_maps_python_to_json_schema` — registry drift,
unrelated to this slice). Untouched by this slice.

The one skip difference is an environment artifact, not a code
change: `test_pass78_captcha_estate.py::test_live_chromium_slider_fixture`
skips ("no chromium binary present") in the before and isolated
runs, whose sacrificial `HOME` has no cached browser, and runs
and passes in the plain after runs, whose real `HOME` does. The
failure set is identical in all four after runs.

### Neighbours — standard 9-file set (250 tests, slice 193 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before (plain) | after (plain) | after (isolated) |
|---|---|---|---|
| collected | 250 | 250 | 250 |
| passed / failed / skipped | 250 / 0 / 1 | **250 / 0 / 1** | **250 / 0 / 1** |
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable) | same | same |

One honest note: the first attempt at the before 9-file run was
killed mid-run because the command mixed base-wt and worktree
test paths (a shell-expansion bug in the run command, not the
code); it was discarded and re-run with fully-qualified base-wt
paths. No test result from the killed run is reported.

### Slice-169 guard test (inside the neighbour runs)

| | before | after |
|---|---|---|
| collected | 4 | 4 |
| passed / failed | **4 / 0** | **4 / 0** |

No guard inventory change was needed: this slice adds no lazy
constant (all three sites are call-time defaults).

### Ruff on touched files

2 files (1 production + the new pin test file):

- Before (base blob via `git show 19ad5f45:` + `--stdin-filename`,
  so the repo config applies): **10 findings** on captcha.py
  (I001 ×1, UP035 ×1, UP037 ×2, B904 ×1, F841 ×1, UP017 ×4),
  all pre-existing.
- After: **10 findings — the same set, lines shifted by the
  edits** (the new `from ..core.paths import nm_path` sits in
  the correct sorted position inside the existing unsorted
  `..core` block, so the pre-existing I001 is unchanged);
  **0** on the new pin file (two F401s it introduced — unused
  `os`/`Path` — were fixed before committing).
- The 10 remaining findings are pre-existing style debt,
  untouched by this slice.

### Census regen + stale numbers

`regen_census.py` (slice-142 one-step, `regen.txt`): test
functions 53,285 → **53,293** (+8 pin tests), test files 2,558 →
**2,559** (+1 new test file), total files 5,865 → **5,866**,
total lines 2,262,795 → **2,262,900** (+105 counted),
`nomorals/` lines 1,472,180 → **1,472,181** (+1 counted).
Pasted into `README.md` (3 spots) and `docs/SUITE_RUNTIME.md`
(date/branch → 2026-12-19 `feat/games-classes-improve-slice198`)
in the same commit, and `tests/test_stale_numbers.py` passes
**7/7** after regen (`stale_after.xml`). No stale figure remains
in either doc (grep for `53,285`, `2,262,795`, `1,472,180`,
`slice197` returns nothing). No `.py` file was added or removed
between regen and commit.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s198/nm_home_doctor`), run from
inside the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s198/tmp`.

- Single attempt (`doctor.log`): exit code **0**, captured
  directly, ~244 s. No retry needed.
- Output: health report, no tracebacks. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 63.5GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–197. The ✗ items are all "not provisioned/installed
  on this machine yet — provisions on demand" items, not failures.

- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s198/doctor.log`.

## Editable-install trap (triggered once, guarded)

The first probe run resolved `nomorals` to the editable install
at `~/workspace/nomorals-2.0` (a duplicated `PYTHONPATH`
assignment in the run command) and was discarded; every run after
that used a single exported `PYTHONPATH=<worktree>` with a
`nomorals.__file__` guard asserting the worktree copy. No
discarded run's output is reported.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work (8,698 files). The plain (non-isolated)
pytest runs wrote three files into the real home —
`~/.nomorals/data/captcha/audit.jsonl` (a captcha-test audit write
landing under the new data-home location, where before the fix it
would have gone to `~/.config/nomorals/captcha/`),
`~/.nomorals/failures/agents.trial.json` and
`~/.nomorals/failures/tools.proxylab.json` (failure telemetry,
same site as slice 196). Per the slice-57 lesson, the three leaked
files were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s198/realhome_leaked/`;
`twin.db` verifies `PRAGMA integrity_check: ok`. Final diff vs the
before snapshot: identical. Nothing else in the real home moved.
The pre-existing `~/.config/nomorals/captcha/audit.jsonl` was not
touched.

## Leftovers

- `nomorals/tools/models_provision.py:435` — HF hub cache
  third-party default; `:514` detection probe. Not nomorals-home
  defaults.
- The old `~/.config/nomorals/captcha` location is **not
  migrated**: no-settings captcha state now looks under
  `$NM_HOME/data/captcha/`; existing state at the old location
  stays readable via an explicit `NOMORALS_CAPTCHA_DIR` (same
  treatment as slice 194's `~/data/commerce.json`). One-time
  consequence recorded in the Decision section: cooldowns and the
  spend ledger reset for no-settings callers; caps still enforced
  from zero.
- Ruff's 10 pre-existing findings on captcha.py (I001, UP035,
  UP037 ×2, B904, F841, UP017 ×4) — pre-existing style debt, not
  this slice's home-seam fix.
- The 17 pre-existing neighbour failures (13 test_captcha.py
  service-path, 4 test_tools_sweep registry drift) and the live
  Boomplay 9-file skip — all pre-existing at base, unrelated,
  untouched.
- The tools/ home census is now complete: with this trio moved,
  every genuine home fallback in `nomorals/tools/` honours
  NM_HOME, except the one classified leftover above (HF
  cache/probe).

## Files changed

- `nomorals/tools/captcha.py` — the three no-settings fallback
  roots via `nm_path("data", "captcha")` + import.
- `tests/test_captcha_xdg_slice198.py` — new, 8 NM_HOME pin tests.
- `README.md`, `docs/SUITE_RUNTIME.md` — census regen.
- `docs/CAPS_SWEEP_SLICE198.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s198/` —
  `probe_before.py` / `probe_before.txt` (base reproduction),
  `probe_unset_base.txt` (NM_HOME-unset base),
  `probe_after.txt` / `probe_unset_after.txt` (after probe),
  `probe_unset.py` (unset leg),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_after2.txt` (real-home snapshots — see Real-home note),
  `realhome_leaked/` (the three leaked files, moved not deleted),
  `newtests_base.txt` / `newtests_base.xml` (pin tests fail on
  base, 1/8 — the explicit-dir pin passes there),
  `newtests_after.txt` / `newtests_after.xml` (pins pass, 8/8),
  `neighbours_before_{1,2,3}.txt/.xml` (302: 284/17/1 ×3),
  `neighbours_before_failures.txt` (the 17-name failure set),
  `neighbours_after_{1,2,3}.txt/.xml` +
  `neighbours_after_iso.txt/.xml` (310: 292/17/0 plain,
  292/17/1 isolated), `neighbours_after_failures.txt` (identical
  17-name set), `neighbours9_before.txt/.xml` (250: 250/0/1),
  `neighbours9_after.txt/.xml` (250: 250/0/1) +
  `neighbours9_after_iso.txt/.xml` (250: 250/0/1),
  `ruff_before.txt` / `ruff_after.txt` / `ruff_after2.txt`
  (10 base → 10 after, all pre-existing, + 0 new),
  `stale_after.txt` / `stale_after.xml` (7/7), `regen.txt` (live
  census numbers), `doctor.log` (exit 0, ~244 s, 14 ✓ / 8 ✗),
  `nm_home_doctor/` (fresh doctor home), `iso_home/` +
  `iso_nmhome/` (isolated pytest homes), `fakehome/` + `nmhome/`
  (sacrificial probe homes), `base-wt/` (pristine-base extraction
  at `19ad5f45` used for the fail-on-base check and the before
  probes), `tmp/` (pytest TMPDIR).
