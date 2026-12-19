# Caps sweep — slice 166: travel default DBs and knowledge dir honour NM_HOME

## What this slice did

Slice 160 left a pre-existing behaviour note for the next organ:
`travel/watchers.py:_DEFAULT_DB` and `travel/whitelabel.py:_DEFAULT_DB`
were `~/.nomorals/travel/<name>.db` regardless of `NM_HOME`, so a
default `PriceWatcher()` / `TravelClientStore()` — and the `/flight`,
`/trip` and `/travelclient` chat drives, which construct them bare —
read/wrote the REAL home even in an isolated-home drive. This slice
fixes the defect at its cause, in the exact slice-160/161/162/163/164/165
shape: all eight frozen travel defaults now resolve lazily through the
repo's existing home-resolution seam (`nomorals/core/paths.py`,
`nm_path` / `nm_home`), at construction/call time instead of import
time. This slice has THREE frozen defaults in the two named files, not
two — a knowledge directory as well as two DBs — and the same-shape
violations in the same organ family (`itinerary.py`'s trips DB and
vault dir, `tracking.py`'s fallback home) are fixed in the same slice;
four new tests pin the behaviour, and five existing patch sites are
updated so their isolation follows the lazy shape. No other organ was
touched.

Worktree `~/workspace/nomorals-2.0-gc-s166`, base `cee9cdd8`
(slice 165 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and
pytest run — see the editable-install trap in slice 161).
`TMPDIR=~/workspace/cap-sweep-scratch/s166/tmp`. All probes and
pytest runs used a sacrificial `HOME` plus an isolated `NM_HOME`
so no run touches the real home (the real
`~/.nomorals/travel/` was snapshotted before/after every probe and
run: untouched throughout — `clients.db` still 2026-12-12 13:18,
`trips.db` still 2026-12-12 13:39, `watches.db` still 2026-12-14
21:40, `knowledge/` still empty, `vault/` still 10 pre-existing
trip dirs).

## Method

1. Read `docs/CAPS_SWEEP_SLICE160.md` through
   `docs/CAPS_SWEEP_SLICE165.md` and followed their fix shape
   exactly, then mapped `nomorals/travel/watchers.py` and
   `nomorals/travel/whitelabel.py` in full and grepped the whole
   `nomorals/travel/` package for hardcoded `~/.nomorals`,
   `Path.home()`, `os.path.expanduser` defaults.
2. Reproduced at base with a probe (scratch, not a test edit):
   `NM_HOME` set to a fresh tmp dir, `HOME` to a sacrificial tmp
   dir (so `expanduser("~")` never points at the real home),
   import the travel modules fresh and drive every default path.
3. Diagnosed the seam: `nomorals/core/paths.py` (`nm_home()` /
   `nm_path(*parts)`) is the canonical home-resolution seam —
   `NM_HOME` wins, default `~/.nomorals` — and it already
   expresses every travel sub-path, including bare directory
   paths (`nm_path("travel", "knowledge")`,
   `nm_path("travel", "vault")`), so it needed no extension, and
   no second home-resolution helper was invented.
4. Fixed production at the cause, added four pinning tests,
   updated five existing patch sites whose isolation assumed the
   frozen default, re-ran the probe (before/after), the travel
   organ tests, the standard 9-file neighbour set, the
   `test_mongo_p5.py` seam lane, the touched test files, ruff,
   the census regen, and doctor.

## Per-path map — which paths were frozen, which already correct

| Path | Before (base) | Verdict |
|---|---|---|
| `watchers.py:77` `_DEFAULT_DB` (import-time `"~/.nomorals/travel/watches.db"`, unexpanded literal) | Frozen at import | **FROZEN — fixed** (lazy `_default_db_path()` via `nm_path` + PEP 562 `__getattr__`) |
| `watchers.py:381` `PriceWatcher.__init__` (`path = db_path or os.path.expanduser(_DEFAULT_DB)`) | Default construction created the DB under `~/.nomorals/travel/` | **FROZEN — fixed** (`db_path or _default_db_path()`) |
| `control.py:77` `control_travel` watch branch | Constructs `PriceWatcher()` bare → frozen default | **FROZEN — fixed** by the store change (no code of its own) |
| `whitelabel.py:57` `_DEFAULT_DB` (import-time `expanduser("~/.nomorals/travel/clients.db")`) | Frozen at import | **FROZEN — fixed** (lazy `_default_db_path()` via `nm_path` + PEP 562 `__getattr__`) |
| `whitelabel.py:58` `_KNOWLEDGE_DIR` (import-time `expanduser("~/.nomorals/travel/knowledge")`) | Frozen at import — a directory default | **FROZEN — fixed** (lazy `_default_knowledge_dir()` via `nm_path` + PEP 562 `__getattr__`) |
| `whitelabel.py:116` `TravelClientStore.__init__` (`path = db_path or _DEFAULT_DB`) | Default construction created the DB under `~/.nomorals/travel/` | **FROZEN — fixed** (`db_path or _default_db_path()`) |
| `whitelabel.py:337-340` `_knowledge_path(client_id)` (`makedirs(_KNOWLEDGE_DIR)`, `join(_KNOWLEDGE_DIR, safe + ".db")`) | Every knowledge read/write landed under the real home | **FROZEN — fixed** (resolves via `_default_knowledge_dir()` at call time) |
| `whitelabel.py:349-350` `_registry_path(client_id)` (same `_KNOWLEDGE_DIR` use, `safe + ".docs.json"`) | The per-client table of contents also leaked to the real home | **FROZEN — fixed** (same helper) |
| `whitelabel.py:368` `client_knowledge(client_id)` | Builds `DocumentIndex(Database(_knowledge_path(...)))` | **FROZEN — fixed** by the `_knowledge_path` change (no code of its own) |
| `whitelabel.py` `add_knowledge` / `answer` / `list_knowledge` | All reach knowledge only through `_knowledge_path` / `_registry_path` | **FROZEN — fixed** by those two changes (no code of their own) |
| `whitelabel.py` `_control_travelclient` (`: ~900`, chat drive) and `register()` tool | Construct `TravelClientStore()` bare → frozen defaults | **FROZEN — fixed** by the store change (no code of their own) |
| `itinerary.py:60` `TRIP_DB` (import-time `expanduser("~/.nomorals/travel/trips.db")`) | Frozen at import | **FROZEN — fixed** (lazy `_default_db_path()` via `nm_path` + PEP 562 `__getattr__`) |
| `itinerary.py:59` `TRIP_VAULT_DIR` (import-time `expanduser("~/.nomorals/travel/vault")`) | Frozen at import — a vault-directory default | **FROZEN — fixed** (lazy `_default_vault_dir()` via `nm_path` + PEP 562 `__getattr__`) |
| `itinerary.py:371-372` `ItineraryBuilder.__init__` (`db_path or TRIP_DB` / `vault_dir or TRIP_VAULT_DIR`, both `_ensure_dir`'d) | Default construction created the DB and the vault under `~/.nomorals/travel/` | **FROZEN — fixed** (`db_path or _default_db_path()` / `vault_dir or _default_vault_dir()`) |
| `control.py:84` `control_travel` trip branch | Constructs `ItineraryBuilder()` bare → frozen defaults | **FROZEN — fixed** by the builder change (no code of its own) |
| `tracking.py:765` `_resolve_home(home, context)` fallback (`Path("~/.nomorals").expanduser()`) | Call-time but hardcoded — when no explicit home and no settings home, every tick ignored `NM_HOME` | **FROZEN — fixed** (`nm_home()`); explicit home and context settings home still win first, unchanged |
| `tracking.py:1257` `run_flight_track_tick_once(home=None, context=None)` | Journalled through `_resolve_home` → the hardcoded fallback | **FROZEN — fixed** by the `_resolve_home` change (no code of its own) |
| `airports.py:83` `_data_home()` | Already `NM_HOME`-aware (`os.environ.get("NM_HOME") or "~/.nomorals"`) | Not a violation — unchanged |
| `refresh.py` | Reaches the data home only via `airports.refreshed_table_path` | Not a violation — unchanged (docstring at `:26` describes the default location, still true when `NM_HOME` is unset) |
| `groups.py:71` `_DEFAULT_DIR` (`Path.home() / ".devon" / "community" / "group_trips"`) | The `.devon` home, not `.nomorals` | Not a violation — unchanged (slice-165 `wa_provisioner.py` `.devon` precedent; see leftovers) |
| `whitelabel.py:10` docstring (`~/.nomorals/travel/knowledge/<client_id>.db`) | Documentation of the default location — still true when `NM_HOME` is unset | Not a violation — unchanged (slice-165 `voice.py` docstring precedent) |
| `itinerary.py:15` docstring (`~/.nomorals/travel/vault/<trip_id>/`) | Same — documentation of the default location | Not a violation — unchanged |

No other hardcoded home path exists in `nomorals/travel/` (grep:
`_DEFAULT_DB` / `_KNOWLEDGE_DIR` / `TRIP_DB` / `TRIP_VAULT_DIR` /
`expanduser` / `Path.home()` / `~/.nomorals` appear only at the
sites above, plus the two docstrings).

`_knowledge_path` callers (all mapped): `client_knowledge` (`:368`,
the only direct caller) and, through it, `add_knowledge` and
`answer`; `_registry_path` is called by `list_knowledge` and
`add_knowledge`. No other caller exists in the tree.

## Probe evidence (base vs after)

Base probe `~/workspace/cap-sweep-scratch/s166/probe_before.py`
(`probe_before.txt`); after probe `probe_after.py`
(`probe_after.txt`); NM_HOME-unset probe `probe_unset.py`
(`probe_unset_base.txt` / `probe_unset_after.txt`).

### Case 1 — isolated NM_HOME, sacrificial HOME (the defect)

| | before (base) | after |
|---|---|---|
| `watchers._DEFAULT_DB` | `~/.nomorals/travel/watches.db` (raw literal) | `<NM_HOME>/travel/watches.db` (= `nm_path("travel", "watches.db")`) |
| under NM_HOME? | **False** | **True** |
| `whitelabel._DEFAULT_DB` | `<sac-HOME>/.nomorals/travel/clients.db` | `<NM_HOME>/travel/clients.db` |
| `whitelabel._KNOWLEDGE_DIR` | `<sac-HOME>/.nomorals/travel/knowledge` | `<NM_HOME>/travel/knowledge` |
| `whitelabel._knowledge_path('tcl_probe')` | `<sac-HOME>/…/knowledge/tcl_probe.db` | `<NM_HOME>/travel/knowledge/tcl_probe.db` |
| `whitelabel._registry_path('tcl_probe')` | `<sac-HOME>/…/knowledge/tcl_probe.docs.json` | `<NM_HOME>/travel/knowledge/tcl_probe.docs.json` |
| `itinerary.TRIP_DB` | `<sac-HOME>/.nomorals/travel/trips.db` | `<NM_HOME>/travel/trips.db` |
| `itinerary.TRIP_VAULT_DIR` | `<sac-HOME>/.nomorals/travel/vault` | `<NM_HOME>/travel/vault` |
| `tracking._resolve_home(None, None)` | `<sac-HOME>/.nomorals` | `<NM_HOME>` (= `nm_home()`) |
| `PriceWatcher()` + `watch` | watch `watch_c8c708c3` created — DB under `~` | Same shape (`watch_10949c98`) — DB only under NM_HOME |
| `TravelClientStore()` + `create` | client `tcl_a5bc077382` created — DB under `~` | Same shape (`tcl_56763db867`) — DB only under NM_HOME |
| `add_knowledge('tcl_probe', …)` | `True`, docs listed — knowledge DB + registry under `~` | Same shape — DB + registry only under NM_HOME |
| `ItineraryBuilder()` + `ingest_email` | trip `trip_58ba0c8d0e` ingested — DB + vault `email.txt` under `~` | Same shape (`trip_552ecff668`) — DB + vault only under NM_HOME |
| `run_flight_track_tick_once(home=None, context=None)` | `ok True, checked 0, alerts 0` | Same shape |
| files under NM_HOME | `[]` (none) | all eight defaults' files |
| files under fake HOME | all eight defaults' files | `[]` (none) |

The base run proves the defect end to end: with `NM_HOME`
isolated, every travel default still resolved under `~` (in the
real world, the real home — here the sacrificial stand-in, so the
real home was never touched).

### Case 2 — NM_HOME unset (default must not move)

Before and after, identical for all eight paths:
`watchers._DEFAULT_DB` = `<HOME>/.nomorals/travel/watches.db` =
`nm_path("travel", "watches.db")` (the base literal expands to
the same path), and likewise `clients.db`, `knowledge`,
`knowledge/<id>.db`, `trips.db`, `vault`, and the track fallback
home `<HOME>/.nomorals` = `nm_home()`. The default location is
unchanged when `NM_HOME` is unset (`ALL_SEAM_MATCH: True` in both
runs).

### Case 3 — laziness (after only): NM_HOME moved AFTER import

Imported with `NM_HOME=A`, then set `NM_HOME=B` post-import: all
eight defaults follow B, not A, and fresh default constructions
after the move write only under B (watches, clients, knowledge
`t cl_moved`, trips, vault all appear under B; nothing new under
A). The base probe proves the old shape did not move: all eight
defaults stayed under `~` while `nm_path` followed the moved home.

### Case 4 — override hook still works (after only)

`mock.patch("nomorals.travel.watchers._DEFAULT_DB", <tmp>)`
still wins (patched read returns the tmp path, construction
creates the patched file, patch exit restores the lazy default);
`mock.patch` on `whitelabel._KNOWLEDGE_DIR` likewise
(construction uses the patched dir, `_knowledge_path` returns
under it); a plain `setattr` on `watchers._DEFAULT_DB`,
`itinerary.TRIP_DB` and `itinerary.TRIP_VAULT_DIR` likewise;
`del` restores the lazy default for all three. No test patch site
for `watchers._DEFAULT_DB` / `itinerary.TRIP_DB` /
`itinerary.TRIP_VAULT_DIR` exists in the tree (grep: none), but
the hook keeps the slice-160 shape so any future patch site keeps
working. The five `_KNOWLEDGE_DIR` patch sites are covered in
"The freeze trap" below.

### Case 5 — explicit args win (after only)

`PriceWatcher(db_path=<explicit>)`,
`TravelClientStore(db_path=<explicit>)`,
`ItineraryBuilder(db_path=<explicit>, vault_dir=<explicit>)`
all create the explicit files; none is the default. Explicit
files created: `w.db`, `c.db`, `t.db`, `v/`.

### Per-client knowledge isolation (after only)

`_knowledge_path("tcl_alpha")` ≠ `_knowledge_path("tcl_beta")`,
same client id → same file, both under the isolated knowledge
dir. `add_knowledge` for both clients, then `answer("tcl_alpha",
"alpha text")` is grounded while `answer("tcl_beta", "beta text")`
returns only the beta doc — client B never sees client A's docs
under the isolated dir, exactly as under the old path.

## Diagnosis — the seam, and why this shape

- `_DEFAULT_DB` / `_KNOWLEDGE_DIR` / `TRIP_DB` /
  `TRIP_VAULT_DIR` were module-level constants evaluated at
  import time (`os.path.expanduser("~/.nomorals/...")`,
  `watchers.py:77` (unexpanded literal),
  `whitelabel.py:57-58`, `itinerary.py:59-60`), consumed as the
  fallback at `watchers.py:381`, `whitelabel.py:116`,
  `itinerary.py:371-372` — and in whitelabel the knowledge
  helpers re-read the raw `_KNOWLEDGE_DIR` constant at `:339-340`
  and `:349-350` instead of a resolved value, so a fix that only
  changed the store constructor would not have been a fix.
  Import-time evaluation is the cause: no later `NM_HOME` change
  can move it. The fix therefore had to be "resolve lazily via
  the seam", not "recompute at import".
- `tracking._resolve_home` was call-time but hardcoded the same
  `~/.nomorals` literal as its last-resort fallback, so it
  ignored `NM_HOME` on every tick without an explicit home or a
  settings home — the same root cause one layer down. It now
  calls the seam (`nm_home()`) at call time; the explicit-home
  and context-settings-home branches are unchanged and still win
  first.
- The seam is `nomorals/core/paths.py`: `nm_home()` reads
  `NM_HOME` at call time (default `~/.nomorals`),
  `nm_path(*parts)` joins under it. Travel importing
  `core.paths` (L1) is layer-clean (`test_layering.py` still
  green in the neighbour set), and `core/paths.py` imports only
  `os`/`pathlib`, so no cycle. The seam already expresses every
  travel sub-path — including bare directory paths
  (`nm_path("travel", "knowledge")`,
  `nm_path("travel", "vault")`) — so it needed no extension, and
  no second home-resolution helper was invented.
- Consumers of the constants (tree-wide grep): only the four
  modules themselves, plus five `_KNOWLEDGE_DIR` test patch sites
  (see below). No other production consumer exists.
- The store/chat/tick paths touch the DBs, vaults and knowledge
  files only through the resolved paths — no behaviour change
  beyond the path (probe: watch / client / knowledge / trip /
  tick shapes identical before/after).

## The freeze trap — why five patch sites had to change

The first after-run surfaced a new failure that is a genuine
finding about the slice-160 shape itself, not a flake:
`test_whitelabel.py::test_default_db_and_knowledge_dir_honour_nm_home`
passed alone (in the 4-pin run) but failed in the full
`test_whitelabel.py` file and in the organ run. Diagnosis
(`probe` + a minimal `assert left == right` experiment proving
pytest prints `-` for the RIGHT operand, `+` for the LEFT):
`wl._KNOWLEDGE_DIR` was frozen at the outer-env value
(`<nmhome_base>/travel/knowledge`) while `nm_path` correctly
followed the test's monkeypatched `NM_HOME`. The freezer was the
file's own earlier tests: `test_knowledge_isolation` and
`test_answer_no_corpus` did a manual save/restore —
`orig = wl._KNOWLEDGE_DIR; wl._KNOWLEDGE_DIR = tmp; finally:
wl._KNOWLEDGE_DIR = orig` — and `orig` is the LAZY value captured
at that moment, so the restore writes it back as a permanent
real module attribute. From then on `_default_knowledge_dir()`
reads the override first and the dir never moves again.

The same hazard applies to `monkeypatch.setattr` on a lazy
constant: its undo path does `getattr(target, name)` to capture
the old value — with PEP 562 `__getattr__` that returns the lazy
value, not "absent" — and writes it back on teardown, freezing
the constant the same way. That is exactly what the three
`monkeypatch.setattr(W, "_KNOWLEDGE_DIR", …)` sites in
`test_travel_whitelabel_failures.py` did. `mock.patch` does not
have this hazard: it checks `target.__dict__[name]` first, sees
the lazy name is not a real attribute, and DELETES the override
on exit, restoring laziness (proven in the after-probe, Case 4).

All five sites were therefore converted to `mock.patch.object`
context managers (same assertions, same isolation intent — the
patch still wins inside the test, and laziness resumes after):
`test_whitelabel.py::test_knowledge_isolation`,
`test_whitelabel.py::test_answer_no_corpus`,
`test_travel_whitelabel_failures.py::test_221_list_knowledge_corrupt_is_empty`,
`test_travel_whitelabel_failures.py::test_252_toc_write_failure_still_returns_true`,
`test_travel_whitelabel_failures.py::test_267_answer_failure_is_ungrounded`
(the last keeps its `monkeypatch.setattr` on the real
`client_knowledge` function, which reverts correctly). The
`_default_knowledge_dir()` docstring now states the rule so the
next patch site uses `mock.patch`. The same hazard exists for
every other organ's lazy constants patched with
`monkeypatch.setattr` or save/restore — notably
`tests/test_ten_packages_tier0.py::_tmp_dbs` on the legal
constants (slice 160) — recorded in leftovers, not fixed here.

## What changed

| File | Change |
|---|---|
| `nomorals/travel/watchers.py` | Import-time `_DEFAULT_DB` constant replaced by `_default_db_path()` (lazy, via `nm_path("travel", "watches.db")`, honouring a reassigned `_DEFAULT_DB` first) + PEP 562 module `__getattr__` for `_DEFAULT_DB` (precedent: `nomorals/books/outline.py:34`, as used in slices 160–165); `__init__` uses `db_path or _default_db_path()`; `from ..core.paths import nm_path` added. Default when `NM_HOME` is unset is byte-identical to before (the old value was an unexpanded literal; the constructor already called `expanduser` on it). |
| `nomorals/travel/whitelabel.py` | Same shape for both constants: `_default_db_path()` via `nm_path("travel", "clients.db")` + `_default_knowledge_dir()` via `nm_path("travel", "knowledge")` + PEP 562 module `__getattr__` for both names; `__init__` uses `db_path or _default_db_path()`; `_knowledge_path` and `_registry_path` resolve via `_default_knowledge_dir()` at call time. |
| `nomorals/travel/itinerary.py` | Same shape for both names: `_default_db_path()` via `nm_path("travel", "trips.db")` + `_default_vault_dir()` via `nm_path("travel", "vault")` + PEP 562 module `__getattr__` for `TRIP_DB` and `TRIP_VAULT_DIR`; `__init__` uses `db_path or _default_db_path()` / `vault_dir or _default_vault_dir()`. |
| `nomorals/travel/tracking.py` | `_resolve_home` fallback → `nm_home()`; `from ..core.paths import nm_home` added. Explicit home and context settings home still win first. |
| `tests/test_price_watchers.py` | New `test_default_db_honours_nm_home`: NM_HOME set after import → watches DB resolves under it; default construction + watch write only there; explicit `db_path` wins; defaults unchanged when `NM_HOME` is unset. |
| `tests/test_whitelabel.py` | New `test_default_db_and_knowledge_dir_honour_nm_home`: same pin for the clients DB + knowledge dir (default construction + client create + knowledge write only there; per-client isolation — two ids → two files, same id → same file, B never sees A's docs; explicit `db_path` wins; unset unchanged). `test_knowledge_isolation` / `test_answer_no_corpus` converted to `mock.patch.object` (see the freeze trap); their assertions are unchanged, and the now-unused `import os` / `pa` / `pb` lines are gone. |
| `tests/test_itinerary.py` | New `test_default_db_and_vault_honour_nm_home`: same pin for the trips DB + vault dir (default construction + email ingest writes DB + vault `email.txt` only there; explicit `db_path`/`vault_dir` win; unset unchanged). |
| `tests/test_travel_tracking.py` | New `test_default_home_honours_nm_home`: `_resolve_home(None, None)` follows NM_HOME set after import; a `FlightWatcher` on the resolved home journals only there; explicit home and context settings home still win; unset fallback unchanged. |
| `tests/test_travel_whitelabel_failures.py` | Three `_KNOWLEDGE_DIR` patch sites converted from `monkeypatch.setattr` to `mock.patch.object` (see the freeze trap); assertions unchanged. |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,238 → **53,242** (+4 new tests), total lines 2,260,057 → **2,260,283**, `nomorals/` lines 1,471,681 → **1,471,772**; files unchanged (2,555 test files, 5,862 files, 3,280 `nomorals/` files). Date/branch → 2026-12-18 `feat/games-classes-improve-slice166`. |
| `docs/CAPS_SWEEP_SLICE166.md` | This doc. |

No `.py` file was added or removed between regen and commit.

### The new tests — fail-on-base verified

All four new tests were run in a pristine base extraction
(`git archive cee9cdd8`, `~/workspace/cap-sweep-scratch/s166/base-wt`,
only the four new test files copied in): they FAIL there
(every default resolves under `~`, not the tmp `NM_HOME`) and
PASS after the fix (`newtests_base.txt` / `newtests_after.txt`).
(The `newtests_base` run used the pre-freeze-trap test files;
the fail mode is the same — the defaults ignore `NM_HOME`.)

### The ruff fix on the new tests

The first ruff-after run surfaced 4 new SIM300 Yoda findings on
the new tests' unset assertions (`assert wl._DEFAULT_DB == …` —
ruff treats the SCREAMING_CASE attribute as a constant, the
slice-160 lesson) and 1 new F841 (`watch` assigned but unused in
the tracking pin). Fixed by binding the unset values to lowercase
locals first and by not assigning the `watch` return; the four
pin tests were re-run after the fix and still pass
(`touched_after.txt`).

## Before / after

### Travel organ tests (28 files)

Every test file importing `nomorals.travel` (union enumerated
from the tree; `test_mongo_p5.py` also imports it and is run
separately as the seam lane below).

| | before | after (final) |
|---|---|---|
| collected | 642 | **646** (+4 new tests) |
| passed / failed / skipped | 641 / 1 / 0 | **645 / 1 / 0 — same 1 pre-existing failure, failure set identical** |

The 1 failure is pre-existing at base, same test name before and
after (verified by diffing the FAILED lists:
`FAILURE-SETS-IDENTICAL`):
`test_gapfix_airport_refresh.py::ValidationTests::test_high_dropped_fraction_fails`
(`'dropped' not found in ''` — a validate_mapping threshold
assertion, unrelated to home paths).

#### First after-run: one new failure, resolved, whole run re-done

The first after-run (`travel_after.txt` / `.xml`, 646 tests, 644
passed / 2 failures) showed the whitelabel pin failing in the
combined run — the freeze trap above, a real interaction, not a
flake. The five patch sites were converted to `mock.patch`, the
SIM300/F841 ruff fixes applied, and the WHOLE organ run was
re-done from scratch (`travel_after2.txt` / `.xml`, 646 tests,
645 passed / 1 failed / 0 skipped — the only failure is the
pre-existing airport one). No partial run is reported as complete.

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

### Travel seam lane — `test_mongo_p5.py`

| | before | after |
|---|---|---|
| collected | 478 | 478 |
| passed / failed / skipped | 10 / 0 / 468 | **10 / 0 / 468 — identical** |

### Own / touched test files (full-file counts)

| file | before | after |
|---|---|---|
| `tests/test_price_watchers.py` | 23, 0 failures | **24, 0 failures** (+1 pin) |
| `tests/test_whitelabel.py` | 12, 0 failures | **13, 0 failures** (+1 pin; 2 tests converted to `mock.patch`) |
| `tests/test_itinerary.py` | 24, 0 failures | **25, 0 failures** (+1 pin) |
| `tests/test_travel_tracking.py` | 83, 0 failures | **84, 0 failures** (+1 pin) |
| `tests/test_travel_whitelabel_failures.py` | 8, 0 failures | **8, 0 failures** (3 patch sites converted, no count change) |
| touched 5 files combined (final run) | — | **154, 0 failures** (`touched_after.txt` / `.xml`) |
| `tests/test_stale_numbers.py` (7 tests, full file, after census regen) | — | **7/7 pass** |

### Ruff on touched files

9 files (4 production + 5 test), base blobs via `git show` piped
through ruff with the repo config (slice-161/162/163/164/165
lesson — compared against the base blob under the same config,
not just the worktree before-run):

- Before (base blobs): **28 errors** (F401 ×8, I001 ×6, F841 ×6,
  SIM105 ×4, UP035 ×1, UP032 ×1, UP017 ×1, F822 ×1).
- After: **26 errors** (F401 ×7, I001 ×6, SIM105 ×4, F841 ×4,
  F822 ×2, UP035 ×1, UP032 ×1, UP017 ×1).
- Delta: F401 −1, F841 −2 — the patch-site conversions removed
  pre-existing unused imports/vars (`import os`, `pa`/`pb` in
  `test_whitelabel.py`); F822 +1 — the new `TRIP_VAULT_DIR` in
  `itinerary.py`'s `__all__`, which ruff cannot see through PEP
  562 `__getattr__`. That is the known artifact of the chosen
  shape, not a regression: the precedent
  `nomorals/books/outline.py` carries the same two F822s
  (`MAX_ORGANIC_CHAPTERS`, `MAX_ORGANIC_WORDS` in its `__all__`).
  No finding touches any changed line except that F822, and no
  new finding was introduced by the new tests (after the SIM300 /
  F841 fix above).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s166/nm_home_doctor`), run from
inside the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s166/tmp`.

- Exit code: **0**, single attempt, ~376 s (~6.3 min, 01:11:54 →
  01:18:10 UTC), captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 73.2GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–165. The 8 ✗ are all "not provisioned/installed
  on this machine yet — provisions on demand" items (php-web,
  temurin-jdk, ghidra-headless, unblob, binwalk, tshark, frida,
  gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s166/doctor.log`.

## Leftovers

- Same `_DEFAULT_DB` import-time-freeze shape in other organs
  (slice 160's list, minus travel now done:
  `triggers/saved_search.py`). Same fix shape applies per organ
  (lazy `_default_db_path()` via `nm_path` + PEP 562 `__getattr__`
  so existing patch sites keep working); each organ is its own
  slice — not sprawled into here.
- `nomorals/tools/` files with their own `~/.nomorals` fallbacks
  (noted in slices 161/162) remain outside this slice's scope.
- `travel/groups.py:71` `_DEFAULT_DIR` uses `Path.home() /
  ".devon" / "community" / "group_trips"` — the `.devon` home,
  not `.nomorals`; out of this slice's seam scope (slice-165
  `wa_provisioner.py` precedent). If the group-trip store should
  ever honour `NM_HOME` it is a separate decision, not this
  slice's defect. Note its test (`test_group_travel.py:278`)
  reassigns `g._DEFAULT_DIR` directly — the same freeze-trap
  shape if that constant ever goes lazy.
- The freeze trap is general: any `monkeypatch.setattr` or
  manual save/restore patch on a PEP 562 lazy constant freezes
  it at the captured value for the rest of the process. The
  known other site is `tests/test_ten_packages_tier0.py::_tmp_dbs`
  (`monkeypatch.setattr` on the legal `_DEFAULT_DB`s from slice
  160) — it patches, then monkeypatch restores the captured lazy
  value as a real attribute, freezing the legal defaults for the
  rest of that process. Auditing and converting every such site
  tree-wide is a follow-up, not this slice's defect.
- `test_gapfix_airport_refresh.py::ValidationTests::test_high_dropped_fraction_fails`
  fails at base (validate_mapping dropped-fraction assertion) —
  pre-existing, unrelated, untouched.
- `test_stale_numbers.py` was failing at base (stale census) and
  is green after this slice's regen; the next slice that moves a
  census number must regen again with the same one-step command.

## Files changed

- `nomorals/travel/watchers.py` — lazy default DB via `nm_path`
  + PEP 562 `__getattr__` for `_DEFAULT_DB`.
- `nomorals/travel/whitelabel.py` — same shape for `_DEFAULT_DB`
  and `_KNOWLEDGE_DIR`; `_knowledge_path` / `_registry_path`
  resolve via the lazy helper; docstring states the `mock.patch`
  rule for patch sites.
- `nomorals/travel/itinerary.py` — same shape for `TRIP_DB` and
  `TRIP_VAULT_DIR`.
- `nomorals/travel/tracking.py` — `_resolve_home` fallback via
  `nm_home()`.
- `tests/test_price_watchers.py`, `tests/test_whitelabel.py`,
  `tests/test_itinerary.py`, `tests/test_travel_tracking.py` — 4 new
  NM_HOME pinning tests.
- `tests/test_whitelabel.py` — 2 tests converted to `mock.patch`.
- `tests/test_travel_whitelabel_failures.py` — 3 patch sites
  converted to `mock.patch.object`.
- `README.md`, `docs/SUITE_RUNTIME.md` — census regen.
- `docs/CAPS_SWEEP_SLICE166.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s166/` —
  `probe_before.py` / `probe_before.txt` (base reproduction),
  `probe_after.py` / `probe_after.txt` (laziness + hook + explicit
  + per-client isolation),
  `probe_unset.py` / `probe_unset_base.txt` /
  `probe_unset_after.txt` (NM_HOME-unset case),
  `realhome_before.txt` / `realhome_after_probe_before.txt` /
  `realhome_after_probe_after.txt` /
  `realhome_after_probe_unset.txt` / `realhome_after_all.txt`
  (real-home snapshots — untouched),
  `travel_files.txt` (28-file organ set),
  `travel_before.txt` / `travel_before.xml` (642: 641/1/0),
  `travel_after.txt` / `travel_after.xml` (646: 644/2/0 —
  intermediate run, superseded: whitelabel pin failed on the
  freeze trap, all resolved),
  `travel_after2.txt` / `travel_after2.xml` (646: 645/1/0, final),
  `fail_before.txt` / `fail_after.txt` / `fail_after2.txt`
  (FAILED list diffs — final set identical to baseline),
  `neighbours_before.txt` / `neighbours_before.xml` (249: 248/0/1),
  `neighbours_after.txt` / `neighbours_after.xml` (249: 248/0/1),
  `mongo_before.txt` / `mongo_before.xml` (478: 10/0/468),
  `mongo_after.txt` / `mongo_after.xml` (478: 10/0/468, identical),
  `newtests_after.txt` / `newtests_after.xml` (4 new tests pass),
  `newtests_base.txt` / `newtests_base.xml` (4 new tests fail on base),
  `touched_after.txt` / `touched_after.xml` (5 touched files,
  154: 154/0/0),
  `wl_alone_after.txt` (whitelabel file alone: pin fails — the
  freeze-trap reproduction),
  `ruff_before.txt` (4 prod files: 16 errors, worktree before-run),
  `ruff_after.txt` / `ruff_after_codes.txt` (8 files: 33 errors —
  intermediate, superseded: included the SIM300/F841 findings
  later fixed),
  `ruff_after2.txt` (9 files, final: 26 errors),
  `ruff_base_testfiles.txt` (4 test files via /tmp copies: 16
  errors — superseded by the stdin comparison below),
  `ruff_base_stdin.txt` / `ruff_base_codes.txt` (9 files, base
  blobs under the repo config: 28 errors),
  `stale_after.txt` / `stale_after.xml` (7/7),
  `regen.txt` (live census numbers),
  `doctor.log` (exit 0, ~376 s),
  `nm_home_doctor/` (fresh doctor home),
  `fakehome*` + `nmhome*` (sacrificial probe/pytest homes),
  `base-wt/` (pristine-base extraction at `cee9cdd8` used for the
  fail-on-base checks), `tmp/` (pytest TMPDIR).
