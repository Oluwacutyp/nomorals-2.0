# Caps sweep — slice 163: marketing default DBs honour NM_HOME

## What this slice did

Slice 160 left a pre-existing behaviour note for the next organ:
`marketing/competitor.py:_DEFAULT_DB` and
`marketing/guardrails.py:_DEFAULT_DB` were
`~/.nomorals/marketing/<name>.db` regardless of `NM_HOME`, so a
default `CompetitorStore()` / `GuardrailStore()` — and the
`/competitor` and `/guardrails` chat drives plus the guardrails
tick, which construct them bare — read/wrote the REAL home even in
an isolated-home drive. This slice fixes the defect at its cause,
in the exact slice-160/161/162 shape: both default DB paths now
resolve lazily through the repo's existing home-resolution seam
(`nomorals/core/paths.py`, `nm_path`), at construction time
instead of import time. The same-shape violations in the same
organ family (`briefs.py`'s inline `expanduser` default,
`aeo.py:_default_db()`, `send.py:_default_db()` — all hardcoding
`~/.nomorals` and ignoring `NM_HOME`) are fixed in the same
slice; three new tests pin the behaviour. No other organ was
touched.

Worktree `~/workspace/nomorals-2.0-gc-s163`, base `a4a2071d`
(slice 162 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and
pytest run — see the editable-install trap in slice 161).
`TMPDIR=~/workspace/cap-sweep-scratch/s163/tmp`. All probes and
pytest runs used a sacrificial `HOME` plus an isolated `NM_HOME`
so no run touches the real home (the real
`~/.nomorals/marketing/` was snapshotted before/after every
probe and run: untouched throughout — `aeo.db` still 2026-12-16
08:34, `briefs.db` still 2026-12-14 20:59, `competitor.db` still
2026-12-14 17:55, `guardrails.db` still 2026-12-14 21:02,
`send_queue.db` still 2026-12-13 00:13).

## Method

1. Read `docs/CAPS_SWEEP_SLICE160.md`,
   `docs/CAPS_SWEEP_SLICE161.md` and
   `docs/CAPS_SWEEP_SLICE162.md` and followed their fix shape
   exactly, then mapped `nomorals/marketing/competitor.py` and
   `nomorals/marketing/guardrails.py` in full and grepped the
   whole `nomorals/marketing/` package for hardcoded
   `~/.nomorals`, `Path.home()`, `os.path.expanduser` defaults.
2. Reproduced at base with a probe (scratch, not a test edit):
   `NM_HOME` set to a fresh tmp dir, `HOME` to a sacrificial tmp
   dir (so `expanduser("~")` never points at the real home),
   import both modules fresh and drive every default path.
3. Diagnosed the seam: `nomorals/core/paths.py` (`nm_home()` /
   `nm_path(*parts)`) is the canonical home-resolution seam —
   `NM_HOME` wins, default `~/.nomorals` — and it already
   expresses every marketing sub-path
   (`nm_path("marketing", "competitor.db")`, etc.), so it needed
   no extension, and no second home-resolution helper was
   invented.
4. Fixed production at the cause, added three pinning tests,
   re-ran the probe (before/after), the marketing organ tests,
   the standard 9-file neighbour set, the touched test files,
   ruff, the census regen, and doctor.

## Per-path map — which paths were frozen, which already correct

| Path | Before (base) | Verdict |
|---|---|---|
| `competitor.py:39` `_DEFAULT_DB` (import-time literal `"~/.nomorals/marketing/competitor.db"`) | Frozen at import | **FROZEN — fixed** (lazy `_default_db_path()` via `nm_path` + PEP 562 `__getattr__`) |
| `competitor.py:516` `_resolve_db` (`p = (db_path or _DEFAULT_DB).strip() or _DEFAULT_DB`, then `os.path.expanduser(p)` if it starts with `~`) | Default construction created the DB under `~/.nomorals/marketing/` | **FROZEN — fixed** by the lazy default; the `expanduser` branch now only fires for an explicit `~/...` path, which is correct there |
| `CompetitorStore.__init__` (`:553`, `self._path = _resolve_db(db_path)`) | Default construction → frozen default | **FROZEN — fixed** by the `_resolve_db` change (no code of its own) |
| `_get_store` (`:928`, chat drive) / `control_competitor` | Constructs `CompetitorStore()` bare → frozen default | **FROZEN — fixed** by the store change (no code of its own) |
| `guardrails.py:47` `_DEFAULT_DB` (import-time literal `"~/.nomorals/marketing/guardrails.db"`) | Frozen at import | **FROZEN — fixed** (lazy `_default_db_path()` via `nm_path` + PEP 562 `__getattr__`) |
| `guardrails.py:102` `_expand` (`path.replace("~", expanduser("~"))` — replaces EVERY `~` in the string) | Only caller is `__init__` `:198`; resolved the frozen default against the real home, bypassing `NM_HOME` entirely | **FROZEN — fixed in both places**: the default no longer passes through `_expand` at all (already absolute from the seam), and `_expand` itself is now `os.path.expanduser(path)` (leading `~` only) |
| `GuardrailStore.__init__` (`:198`, `path = _expand(db_path or _DEFAULT_DB)`) | Default construction created the DB under `~/.nomorals/marketing/` | **FROZEN — fixed** (`_expand(db_path) if db_path else _default_db_path()`) |
| `run_guardrails_once` (`:1250`, tick) / `_get_store` (`:1376`, chat drive) | Construct `GuardrailStore()` bare → frozen default | **FROZEN — fixed** by the store change (no code of its own) |
| `briefs.py:476` `BriefStore.__init__` inline `db_path or os.path.expanduser("~/.nomorals/marketing/briefs.db")` | Call-time but hardcoded — ignored `NM_HOME` on every construction | **FROZEN — fixed** (`db_path or str(nm_path("marketing", "briefs.db"))`) |
| `aeo.py:675` `_default_db()` (`os.path.expanduser("~/.nomorals/marketing")`) | Call-time but hardcoded — ignored `NM_HOME` on every call | **FROZEN — fixed** (`nm_path("marketing") / "aeo.db"`) |
| `send.py:61` `_default_db()` (`expanduser("~")` + `".nomorals" / "marketing"`) | Call-time but hardcoded — ignored `NM_HOME` on every call | **FROZEN — fixed** (`nm_path("marketing") / "send_queue.db"`) |
| `competitor.py:539` `os.path.expanduser(p)` in `_resolve_db` | Only reached for an explicit `~/...` path (the default is now absolute) — expanding a caller-supplied `~` against the real home is correct | Not a violation — unchanged |
| `guardrails.py:136` `os.path.expanduser(path)` in fixed `_expand` | Same: only reached for an explicit path | Not a violation — unchanged (see `_expand` decision below) |

### `_expand`: callers, inputs, and the fix decision

`_expand` has exactly ONE caller in the tree: `GuardrailStore.__init__`
(`guardrails.py:198`). Its inputs and what each produced at base:

| Input | Before (base) | After |
|---|---|---|
| default `"~/.nomorals/marketing/guardrails.db"` | `<real HOME>/.nomorals/marketing/guardrails.db` — `NM_HOME` bypassed | **never reaches `_expand`** — the default is the absolute seam path |
| explicit `"~/custom.db"` | `<real HOME>/custom.db` (correct) | `<real HOME>/custom.db` — identical (proven by probe + test) |
| explicit absolute `"/tmp/abs.db"` | `"/tmp/abs.db"` | `"/tmp/abs.db"` — identical |
| `":memory:"` | `":memory:"` | `":memory:"` — identical |
| `"/tmp/a~b.db"` (a `~` mid-path) | `"/tmp/a<HOME>b.db"` — **mangled** | `"/tmp/a~b.db"` — untouched (the bug, fixed) |
| `"~/x~y.db"` | `"<HOME>/x<HOME>y.db"` — **mangled** | `"<HOME>/x~y.db"` — only the leading `~` expands |

The fix is therefore in BOTH places, deliberately: the default
bypasses `_expand` (so no home resolution ever touches a seam
path), and `_expand` itself is fixed at its cause
(`str.replace("~", ...)` → `os.path.expanduser`, leading `~`
only) because its every-`~` replacement was a latent path-mangling
bug for any explicit path containing a `~` — not just the default.
No caller-visible behaviour changes for any sane explicit path.

## Probe evidence (base vs after)

Base probe `~/workspace/cap-sweep-scratch/s163/probe_before.py`
(`probe_before.txt`); after probe `probe_after.py`
(`probe_after.txt`).

### Case 1 — isolated NM_HOME, sacrificial HOME (the defect)

| | before (base) | after |
|---|---|---|
| `competitor._DEFAULT_DB` | `~/.nomorals/marketing/competitor.db` (literal, unexpanded) | `<NM_HOME>/marketing/competitor.db` (= `nm_path("marketing", "competitor.db")`) |
| under NM_HOME? | **False** | **True** |
| `guardrails._DEFAULT_DB` | `~/.nomorals/marketing/guardrails.db` (literal, unexpanded) | `<NM_HOME>/marketing/guardrails.db` |
| under NM_HOME? | **False** | **True** |
| `aeo._default_db()` | `<sac-HOME>/.nomorals/marketing/aeo.db` | `<NM_HOME>/marketing/aeo.db` |
| `send._default_db()` | `<sac-HOME>/.nomorals/marketing/send_queue.db` | `<NM_HOME>/marketing/send_queue.db` |
| `briefs` default | `<sac-HOME>/.nomorals/marketing/briefs.db` | `<NM_HOME>/marketing/briefs.db` (via construction) |
| `CompetitorStore()` + `track` | tracked `rivalbrand/instagram` — DB file created under `~`, nothing under NM_HOME | Same shape — DB created under NM_HOME only |
| `GuardrailStore()` + `add_rule` | rule added, 1 rule — DB under `~` | Same shape — DB under NM_HOME only |
| `BriefStore()` / `AEOTracker()` / `SendEngine()` | DBs created under `~` | DBs created under NM_HOME only |
| files under NM_HOME | `[]` (none) | `['marketing/aeo.db', 'marketing/briefs.db', 'marketing/competitor.db', 'marketing/guardrails.db', 'marketing/send_queue.db']` |
| files under fake HOME | all five `*.db` under `.nomorals/marketing/` | only `.nomorals/whatsapp_cost.db` — a pre-existing side effect of importing `send` (the `social/whatsapp_cost` CostTracker default, outside this slice's scope; see leftovers) |

The base run proves the defect end to end: with `NM_HOME`
isolated, every marketing default still resolved under `~` (in
the real world, the real home — here the sacrificial stand-in, so
the real home was never touched).

### Case 2 — NM_HOME unset (default must not move)

Before and after, identical for all five paths:
`competitor._DEFAULT_DB` =
`<HOME>/.nomorals/marketing/competitor.db` =
`nm_path("marketing", "competitor.db")`, and likewise
`guardrails.db`, `aeo.db`, `send_queue.db`, `briefs.db` under
`<HOME>/.nomorals/marketing/`. The default location is unchanged
when `NM_HOME` is unset.

### Case 3 — laziness (after only): NM_HOME moved AFTER import

Imported with `NM_HOME=A`, then set `NM_HOME=B` post-import: all
five defaults follow B, not A (`competitor._DEFAULT_DB`,
`guardrails._DEFAULT_DB`, `aeo._default_db()`,
`send._default_db()`, and a fresh `CompetitorStore()` after the
move creates its DB only under B
(`['<B>/marketing/competitor.db']`)). The base probe proves the
old shape did not move: both `_DEFAULT_DB` literals stayed
`~/.nomorals/...` and all three call-time paths stayed under `~`
while `nm_path` followed the moved home.

### Case 4 — override hook still works (after only)

`mock.patch("nomorals.marketing.competitor._DEFAULT_DB", <tmp>)`
still wins (patched read returns the tmp path, construction
creates the patched file, patch exit restores the lazy default);
a plain `setattr` on guardrails likewise; `del` restores the
lazy default. No test patch site for either module exists in the
tree (grep: none — the only `_DEFAULT_DB` patch sites are the
legal ones in `test_ten_packages_tier0.py`), but the hook keeps
the slice-160 shape so any future patch site keeps working.

### Case 5 — explicit db_path wins (after only)

`CompetitorStore(db_path=<explicit>)` creates the explicit file;
it is not the default. `GuardrailStore(db_path="~/custom.db")`
creates `<real HOME>/custom.db` (the explicit `~` still expands
against the real home — proven in the probe and the new test).
`GuardrailStore(db_path=":memory:")` accepts and stores a rule;
`CompetitorStore(db_path=":memory:")` tracks. Unchanged
behaviour, proven, not assumed.

## Diagnosis — the seam, and why this shape

- `_DEFAULT_DB` was a module-level constant evaluated at import
  time (a plain `"~/.nomorals/..."` literal in both files),
  consumed as the fallback at `competitor.py:516` and
  `guardrails.py:198`. Import-time evaluation is the cause: no
  later `NM_HOME` change can move it. The fix therefore had to be
  "resolve lazily via the seam", not "recompute at import".
- The other three paths were call-time but hardcoded the same
  `~/.nomorals` literal (or `Path.home()`-equivalent
  `expanduser("~")`), so they ignored `NM_HOME` on every call —
  the same root cause one layer down. Each now calls the seam at
  call time.
- The seam is `nomorals/core/paths.py`: `nm_home()` reads
  `NM_HOME` at call time (default `~/.nomorals`),
  `nm_path(*parts)` joins under it. Marketing importing
  `core.paths` (L1) is layer-clean, and `core/paths.py` imports
  only `os`/`pathlib`, so no cycle. The seam already expresses
  every marketing sub-path, so it needed no extension — and no
  second home-resolution helper was invented in the marketing
  package.
- Consumers of `_DEFAULT_DB` (tree-wide grep): only the two
  modules themselves. No test patch site exists.
- The store/chat/tick paths touch the DB only through the
  resolved path — no behaviour change beyond the path (probe:
  track / add_rule / list shapes identical before/after).

## What changed

| File | Change |
|---|---|
| `nomorals/marketing/competitor.py` | Import-time `_DEFAULT_DB` literal replaced by `_default_db_path()` (lazy, via `nm_path("marketing", "competitor.db")`, honouring a reassigned `_DEFAULT_DB` first) + PEP 562 module `__getattr__` for `_DEFAULT_DB` (precedent: `nomorals/books/outline.py:34`, as used in slices 160–162); `_resolve_db` uses `db_path or _default_db_path()`; `from ..core.paths import nm_path` added. Default when `NM_HOME` is unset is byte-identical to before. |
| `nomorals/marketing/guardrails.py` | Same shape: `_default_db_path()` via `nm_path("marketing", "guardrails.db")` + PEP 562 `__getattr__`; `__init__` uses `_expand(db_path) if db_path else _default_db_path()` so the default never passes through `_expand`; `_expand` itself fixed from `path.replace("~", expanduser("~"))` to `os.path.expanduser(path)` (leading `~` only); top-level `import os` added. |
| `nomorals/marketing/briefs.py` | `BriefStore.__init__` default → `db_path or str(nm_path("marketing", "briefs.db"))`; `from ..core.paths import nm_path` added. (No module constant existed, so no `__getattr__` was needed — slice-161 medusa shape.) |
| `nomorals/marketing/aeo.py` | `_default_db()` → `nm_path("marketing") / "aeo.db"` (makedirs + `:memory:` fallback unchanged); `from ..core.paths import nm_path` added. |
| `nomorals/marketing/send.py` | `_default_db()` → `nm_path("marketing") / "send_queue.db"` (makedirs + `:memory:` fallback unchanged); `from ..core.paths import nm_path` added. |
| `tests/test_competitor.py` | New `test_default_db_honours_nm_home`: NM_HOME set after import → default resolves under it; construction + track write only there; explicit `db_path` wins; default unchanged when `NM_HOME` is unset. (`import os` added for the `endswith` check.) |
| `tests/test_guardrails.py` | New `test_default_db_honours_nm_home`: same pin for guardrails, plus explicit `~/custom.db` expanding to the real home, `:memory:` still working, and `_expand` leaving a mid-path `~` untouched. |
| `tests/test_marketing_standalone.py` | New `test_marketing_default_dbs_honour_nm_home`: same pin for the aeo / briefs / send defaults (paths + default construction writes only under the isolated home); defaults unchanged when `NM_HOME` is unset. |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,228 → **53,231** (+3 new tests), total lines 2,259,608 → **2,259,763**, `nomorals/` lines 1,471,542 → **1,471,588**; files unchanged (2,555 test files, 5,862 files, 3,280 `nomorals/` files). Date/branch → 2026-12-18 `feat/games-classes-improve-slice163`. |
| `docs/CAPS_SWEEP_SLICE163.md` | This doc. |

No `.py` file was added or removed between regen and commit.

### The new tests — fail-on-base verified

All three new tests were run in a pristine base extraction
(`git archive a4a2071d`, `~/workspace/cap-sweep-scratch/s163/base-wt`,
only the three new test files copied in): they FAIL there
(`test_default_db_honours_nm_home` at `test_competitor.py` and at
`test_guardrails.py`, `test_marketing_default_dbs_honour_nm_home`
at `test_marketing_standalone.py:420` — every default resolves
under `~`, not the tmp `NM_HOME`) and PASS after the fix
(`newtests_base.txt` / `newtests_after.txt`).

## Before / after

### Marketing organ tests (19 files)

`test_aeo.py`, `test_aeo_failures.py`, `test_briefs.py`,
`test_briefs_failures.py`, `test_briefs_importfix.py`,
`test_briefs_queue_id.py`, `test_competitor.py`,
`test_guardrails.py`, `test_marketing_failures.py`,
`test_marketing_standalone.py`, `test_marketing_sweep.py`,
`test_send.py`, `test_send_campaign_failures.py`,
`test_send_hygiene_failures.py`, `test_send_init_failures.py`,
`test_send_module_helper_failures.py`,
`test_send_queue_delivery_failures.py`,
`test_send_tail_failures.py`,
`test_send_template_provider_failures.py`.

(Enumerated from the tree: every test file importing
`nomorals.marketing.*`. The name-similar
`test_gapfix_marketdesk.py`, `test_gapfix_plugin_marketplace.py`,
`test_integrations_market_data_failures.py`,
`test_llm_guardrails.py`, `test_market_data.py`,
`test_market_data_sources.py`, `test_market_read.py` do NOT
import `nomorals.marketing` and are not in this set.)

| | before | after |
|---|---|---|
| collected | 426 | **429** (+3 new tests) |
| passed / failed / skipped | 426 / 0 / 0 | **429 / 0 / 0** |

### Neighbours — standard 9-file set (249 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | 248 / 0 / 1 | **248 / 0 / 1 — identical** |
| skip | `test_9_boomplay_search_live` (http_403) | same |

### Own / touched test files

| file | before | after |
|---|---|---|
| `tests/test_competitor.py` + `tests/test_guardrails.py` + `tests/test_marketing_standalone.py` (new tests only) | — | 3 new tests pass (`newtests_after.txt`); all 3 fail on pristine base (`newtests_base.txt`) |
| `tests/test_stale_numbers.py` (7 tests, full file, after census regen) | — | **7/7 pass** |

### Ruff on touched files

8 files (`nomorals/marketing/competitor.py`,
`nomorals/marketing/guardrails.py`,
`nomorals/marketing/briefs.py`, `nomorals/marketing/aeo.py`,
`nomorals/marketing/send.py`, `tests/test_competitor.py`,
`tests/test_guardrails.py`,
`tests/test_marketing_standalone.py`):

- Production files, before (base blobs, slice-161/162 lesson —
  compared against the base blob, not just the worktree
  before-run): **21 errors**, all pre-existing (SIM905 ×4,
  I001 ×4, UP035 ×2, SIM108 ×2, F401 ×2, E731 ×2, UP017 ×1,
  F841 ×1, E402 ×1, B905 ×1, B007 ×1).
- Production files, after: **21 errors, identical code multiset**
  — nothing new (line numbers shifted by the added lines only).
- Test files, before (base blobs): **5 errors**, all
  pre-existing (I001 ×2, F401 ×2, E702 ×1).
- Test files, after: **4 errors** — the same set minus one
  pre-existing F401 (`os` imported but unused in
  `test_guardrails.py:6`), which the new test now uses, so the
  finding is gone as a side effect. Nothing new on any changed
  line; no finding touches the new tests' lines.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`, run
from inside the worktree with `PYTHONPATH` pointed at the
worktree and `TMPDIR=~/workspace/cap-sweep-scratch/s163/tmp`.
(The `NM_HOME=~/...` assignment expanded against the sacrificial
`HOME` set on the same command line, so the doctor home landed
at `fakehome/workspace/cap-sweep-scratch/s163/nm_home_doctor/` —
still an isolated fresh home, never the real home; the log's
database line confirms it.)

- Exit code: **0**, single attempt, ~258 s (~4.3 min, 22:21:47 →
  22:26:05 UTC), captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 74.7GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–162. The 8 ✗ are all "not provisioned/installed
  on this machine yet — provisions on demand" items (php-web,
  temurin-jdk, ghidra-headless, unblob, binwalk, tshark, frida,
  gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s163/doctor.log`.

## Leftovers

- Same `_DEFAULT_DB` import-time-freeze shape in other organs
  (slice 160's list, minus marketing now done:
  `matching/batches.py`, `matching/questionnaire.py`,
  `social/profiles.py`, `social/voice_notes.py`,
  `travel/watchers.py`, `travel/whitelabel.py`,
  `triggers/saved_search.py`). Same fix shape applies per organ
  (lazy `_default_db_path()` via `nm_path` + PEP 562 `__getattr__`
  so existing patch sites keep working); each organ is its own
  slice — not sprawled into here.
- Importing `nomorals.marketing.send` creates
  `.nomorals/whatsapp_cost.db` under the current home (seen in
  both the base and after probes under the sacrificial HOME) —
  the `social/whatsapp_cost` CostTracker default, a same-shape
  home default in the social organ, outside this slice's
  `nomorals/marketing/` scope; same fix shape applies there.
- `nomorals/tools/` files with their own `~/.nomorals` fallbacks
  (noted in slices 161/162) remain outside this slice's scope.
- `test_stale_numbers.py` was failing at base (stale census) and
  is green after this slice's regen; the next slice that moves a
  census number must regen again with the same one-step command.

## Files changed

- `nomorals/marketing/competitor.py` — lazy default DB via
  `nm_path` + PEP 562 `__getattr__` for `_DEFAULT_DB`.
- `nomorals/marketing/guardrails.py` — same shape, plus the
  default bypasses `_expand` and `_expand` itself now expands
  only a leading `~`.
- `nomorals/marketing/briefs.py`, `nomorals/marketing/aeo.py`,
  `nomorals/marketing/send.py` — same organ-family defaults via
  the seam.
- `tests/test_competitor.py`, `tests/test_guardrails.py`,
  `tests/test_marketing_standalone.py` — 3 new NM_HOME pinning
  tests.
- `README.md`, `docs/SUITE_RUNTIME.md` — census regen.
- `docs/CAPS_SWEEP_SLICE163.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s163/` —
  `probe_before.py` / `probe_before.txt` (base reproduction),
  `probe_after.py` / `probe_after.txt` (laziness + hook + explicit
  + `_expand` table + unset),
  `realhome_before.txt` / `realhome_after_probe_before.txt` /
  `realhome_after_probe_after.txt` (real-home snapshots —
  untouched),
  `marketing_before.txt` / `marketing_before.xml` (426: 426/0/0),
  `marketing_after.txt` / `marketing_after.xml` (429: 429/0/0),
  `neighbours_before.txt` / `neighbours_before.xml` (249: 248/0/1),
  `neighbours_after.txt` / `neighbours_after.xml` (249: 248/0/1),
  `newtests_after.txt` / `newtests_after.xml` (3 new tests pass),
  `newtests_base.txt` / `newtests_base.xml` (3 new tests fail on base),
  `ruff_before.txt` (5 prod files: 21 errors),
  `ruff_after.txt` (8 files: 25 errors — 21 prod identical + 4
  test, one pre-existing F401 gone by use),
  `competitor_base.py` / `guardrails_base.py` / `briefs_base.py` /
  `aeo_base.py` / `send_base.py` / `test_competitor_base.py` /
  `test_guardrails_base.py` /
  `test_marketing_standalone_base.py` (base blobs for the ruff check),
  `stale_after.txt` / `stale_after.xml` (7/7),
  `regen.txt` (live census numbers),
  `doctor.log` (see Boot check),
  `nm_home_doctor/` (fresh doctor home),
  `fakehome/` + `fakehome2/` + `nmhome/` + `nmhome_after/` +
  `nmhome_b/` (sacrificial probe/pytest homes),
  `base-wt/` (pristine-base extraction at `a4a2071d` used for the
  fail-on-base check of the new tests), `tmp/` (pytest TMPDIR).
