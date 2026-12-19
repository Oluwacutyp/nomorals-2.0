# Caps sweep — slice 165: social default DBs and vaults honour NM_HOME

## What this slice did

Slice 160 left a pre-existing behaviour note for the next organ:
`social/profiles.py:_DEFAULT_DB` and `social/voice_notes.py:_DEFAULT_DB`
were `~/.nomorals/social/<name>.db` regardless of `NM_HOME`, so a
default `ProfileStore()` / `VoiceNoteStore()` — and the `/uprofile`
and `/vnote` chat drives, which construct them bare — read/wrote the
REAL home even in an isolated-home drive. This slice fixes the defect
at its cause, in the exact slice-160/161/162/163/164 shape: all nine
frozen social defaults now resolve lazily through the repo's existing
home-resolution seam (`nomorals/core/paths.py`, `nm_path`), at
construction/call time instead of import time. This slice has THREE
frozen defaults in the two named files, not two — a vault dir as well
as two DBs — and the same-shape violations in the same organ family
(`whatsapp_cost.py`'s CostTracker default, `drafts.py`'s queue
default, `leads.py`'s default, `voice.py`'s profile path and
evergreen DB) are fixed in the same slice; six new tests pin the
behaviour, one existing test is re-pinned to the seam, and two test
fixtures are updated so their isolation follows the seam. No other
organ was touched.

Worktree `~/workspace/nomorals-2.0-gc-s165`, base `e421cebf`
(slice 164 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and
pytest run — see the editable-install trap in slice 161).
`TMPDIR=~/workspace/cap-sweep-scratch/s165/tmp`. All probes and
pytest runs used a sacrificial `HOME` plus an isolated `NM_HOME`
so no run touches the real home (the real
`~/.nomorals/social/` was snapshotted before/after every probe and
run: untouched throughout — `evergreen.db` still 2026-12-11 19:54,
`leads.db` still 2026-12-10 05:53, `profiles.db` still
2026-12-14 00:46, `voice_notes.db` still 2026-12-14 21:40; likewise
`~/.nomorals/whatsapp_cost.db` still 2026-12-16 08:33 and
`~/.nomorals/social_drafts.db` still 2026-12-14 14:13).

## Method

1. Read `docs/CAPS_SWEEP_SLICE160.md` through
   `docs/CAPS_SWEEP_SLICE164.md` and followed their fix shape
   exactly, then mapped `nomorals/social/profiles.py` and
   `nomorals/social/voice_notes.py` in full and grepped the whole
   `nomorals/social/` package for hardcoded `~/.nomorals`,
   `Path.home()`, `os.path.expanduser` defaults.
2. Reproduced at base with a probe (scratch, not a test edit):
   `NM_HOME` set to a fresh tmp dir, `HOME` to a sacrificial tmp
   dir (so `expanduser("~")` never points at the real home),
   import the social modules fresh and drive every default path.
3. Diagnosed the seam: `nomorals/core/paths.py` (`nm_home()` /
   `nm_path(*parts)`) is the canonical home-resolution seam —
   `NM_HOME` wins, default `~/.nomorals` — and it already
   expresses every social sub-path, including bare directory
   paths (`nm_path("social", "voice_notes")`,
   `nm_path("social", "voice_intros")`), so it needed no
   extension, and no second home-resolution helper was invented.
4. Fixed production at the cause, added six pinning tests,
   re-pinned one existing test to the seam, updated two test
   fixtures whose isolation assumed the frozen default, re-ran
   the probe (before/after), the social organ tests, the standard
   9-file neighbour set, the `test_mongo_p5.py` seam lane, the
   touched test files, ruff, the census regen, and doctor.

## Per-path map — which paths were frozen, which already correct

| Path | Before (base) | Verdict |
|---|---|---|
| `profiles.py:86` `_DEFAULT_DB` (import-time `expanduser("~/.nomorals/social/profiles.db")`) | Frozen at import | **FROZEN — fixed** (lazy `_default_db_path()` via `nm_path` + PEP 562 `__getattr__`) |
| `profiles.py:229` `ProfileStore.__init__` (`path = db_path or _DEFAULT_DB`) | Default construction created the DB under `~/.nomorals/social/` | **FROZEN — fixed** (`db_path or _default_db_path()`) |
| `profiles.py:477` `voice_vault_dir()` staticmethod (inline `expanduser("~/.nomorals/social/voice_intros")` + `makedirs`) | A frozen directory default, not a DB — every `set_voice_intro` copied audio under the real home | **FROZEN — fixed** (`str(nm_path("social", "voice_intros"))`; still `makedirs`, still a staticmethod, no signature change) |
| `control_uprofile` (`: ~900`, chat drive) | Constructs `ProfileStore()` bare → frozen defaults | **FROZEN — fixed** by the store change (no code of its own) |
| `voice_notes.py:66` `_DEFAULT_DB` (import-time `expanduser("~/.nomorals/social/voice_notes.db")`) | Frozen at import | **FROZEN — fixed** (lazy `_default_db_path()` via `nm_path` + PEP 562 `__getattr__`) |
| `voice_notes.py:67` `_DEFAULT_VAULT` (import-time `expanduser("~/.nomorals/social/voice_notes")`) | Frozen at import — a vault-directory default | **FROZEN — fixed** (lazy `_default_vault_dir()` via `nm_path` + PEP 562 `__getattr__` for both names) |
| `voice_notes.py:135` `os.makedirs(os.path.dirname(db_path or _DEFAULT_DB), ...)` | Read the frozen constant instead of the resolved value | **FROZEN — fixed** (`os.path.dirname(self._db_path)`) |
| `voice_notes.py:154` `sqlite3.connect(db_path or _DEFAULT_DB)` | Read the frozen constant instead of the resolved value | **FROZEN — fixed** (`sqlite3.connect(self._db_path)`) |
| `voice_notes.py:133-134` `self._vault = vault_dir or _DEFAULT_VAULT` / `self._db_path = db_path or _DEFAULT_DB` | Default construction → frozen defaults | **FROZEN — fixed** (`vault_dir or _default_vault_dir()` / `db_path or _default_db_path()`); all three DB uses now agree on `self._db_path` (single resolution point) |
| `control_vnote` (chat drive) | Constructs `VoiceNoteStore()` bare → frozen defaults; the `send` branch rebuilds with `db_path=s._db_path, vault_dir=s._vault` | **FROZEN — fixed** by the store change (no code of its own; the rebuild already carried the resolved values) |
| `whatsapp_cost.py:178` `CostTracker.__init__` inline `db_path or os.path.expanduser("~/.nomorals/whatsapp_cost.db")` | Call-time but hardcoded — importing `nomorals.marketing.send` (which constructs a bare `CostTracker`) created `.nomorals/whatsapp_cost.db` under the current home (slice 163 leftover) | **FROZEN — fixed** (`db_path or str(nm_path("whatsapp_cost.db"))`; slice-163 `briefs.py` shape — no module constant existed, so no `__getattr__`) |
| `drafts.py:204-205` `_db_path(explicit)` (`Path.home() / ".nomorals" / "social_drafts.db"`) | Call-time but hardcoded — ignored `NM_HOME` on every call; `post_scheduled_draft` / `make_draft_post_fn` construct `DraftQueue()` bare | **FROZEN — fixed** (`nm_path("social_drafts.db")`) |
| `leads.py:36-45` `_default_db()` (`Path.home() / ".nomorals" / "social" / "leads.db"`) | Call-time but hardcoded — ignored `NM_HOME` on every call; `LeadStore.__init__` (`:174`, `path = db_path or _default_db()`) | **FROZEN — fixed** (`nm_path("social", "leads.db")`); the `:memory:` fallback on home-resolution failure is unchanged |
| `voice.py:61-64` `voice_profile_path()` (`Path.home() / ".nomorals" / "social" / "voice_profile.json"`) | Call-time but hardcoded — ignored `NM_HOME` on every call; `VoiceProfile.save()` / `.load()` default through it | **FROZEN — fixed** (`nm_path("social", "voice_profile.json")`) |
| `voice.py:67-70` `_home_db(name)` (`Path.home() / ".nomorals" / "social" / name`) | Call-time but hardcoded — ignored `NM_HOME` on every call; `EvergreenQueue.__init__` (`:663`, `_home_db("evergreen.db")`) | **FROZEN — fixed** (`nm_path("social", name)`) |
| `voice.py:22` docstring (`~/.nomorals/social/`) | Documentation of the default location — still true when `NM_HOME` is unset | Not a violation — unchanged (slice-164 `tools.py` docstring precedent) |
| `social/chat/helpdesk.py:840-843` | Already `NM_HOME`-aware (`os.environ.get("NM_HOME", "") or Path.home() / ".nomorals"`) | Not a violation — unchanged |
| `social/chat/packs.py:422-423` | Already `NM_HOME`-aware (same shape as helpdesk) | Not a violation — unchanged |
| `social/chat/live_tick.py:112` `state_dir(home)` | Home comes from the caller's settings object, never hardcoded | Not a violation — unchanged |
| `social/chat/two_bots.py:192-193` `_anchor(path)` | Anchors a caller-supplied relative path to the configured home dir; no `.nomorals` default | Not a violation — unchanged |
| `social/chat/makers.py:1433` | `U2NET_HOME` model path — a different home, not `NM_HOME` | Not a violation — unchanged |
| `social/chat/discord_qr_login.py:140,197` | `~/discord-qr.png`, `~/.devon-secrets` — not `.nomorals` paths | Not a violation — unchanged |
| `social/pairing.py:272,439`, `social/pairing_web.py:587,686` (`Path.home()` as the default `home` param) | Node/PHP binary-ladder lookup — runtime discovery, injectable `home` param, not a `.nomorals` data-home default | Not a violation — unchanged (see leftovers) |
| `social/wa_provisioner.py:232` | `Path.home() / ".devon" / "whatsapp-sessions"` — the `.devon` home, not `.nomorals` | Not a violation — unchanged (see leftovers) |

No other hardcoded home path exists in `nomorals/social/` (grep:
`_DEFAULT_DB` / `_DEFAULT_VAULT` / `expanduser` /
`Path.home()` / `~/.nomorals` appear only at the sites above,
plus the `voice.py` docstring).

## Probe evidence (base vs after)

Base probe `~/workspace/cap-sweep-scratch/s165/probe_before.py`
(`probe_before.txt`); after probe `probe_after.py`
(`probe_after.txt`); NM_HOME-unset probe `probe_unset.py`
(`probe_unset_base.txt` / `probe_unset_after.txt`).

### Case 1 — isolated NM_HOME, sacrificial HOME (the defect)

| | before (base) | after |
|---|---|---|
| `profiles._DEFAULT_DB` | `<sac-HOME>/.nomorals/social/profiles.db` | `<NM_HOME>/social/profiles.db` (= `nm_path("social", "profiles.db")`) |
| under NM_HOME? | **False** | **True** |
| `profiles.voice_vault_dir()` | `<sac-HOME>/.nomorals/social/voice_intros` | `<NM_HOME>/social/voice_intros` |
| `voice_notes._DEFAULT_DB` | `<sac-HOME>/.nomorals/social/voice_notes.db` | `<NM_HOME>/social/voice_notes.db` |
| `voice_notes._DEFAULT_VAULT` | `<sac-HOME>/.nomorals/social/voice_notes` | `<NM_HOME>/social/voice_notes` |
| `whatsapp_cost CostTracker().db_path` | `<sac-HOME>/.nomorals/whatsapp_cost.db` | `<NM_HOME>/whatsapp_cost.db` |
| `drafts._db_path(None)` | `<sac-HOME>/.nomorals/social_drafts.db` | `<NM_HOME>/social_drafts.db` |
| `leads._default_db()` | `<sac-HOME>/.nomorals/social/leads.db` | `<NM_HOME>/social/leads.db` |
| `voice.voice_profile_path()` | `<sac-HOME>/.nomorals/social/voice_profile.json` | `<NM_HOME>/social/voice_profile.json` |
| `voice._home_db('evergreen.db')` | `<sac-HOME>/.nomorals/social/evergreen.db` | `<NM_HOME>/social/evergreen.db` |
| `ProfileStore()` + `create` + `set_voice_intro` | profile `prof_6d25c47e` created, intro copied to `voice_intros/prof_6d25c47e.wav` — under `~` | Same shape (`prof_d557b59b`) — DB + intro only under NM_HOME |
| `VoiceNoteStore()` + `store_voice_note` | note `vn_f920cf0f` stored — vault copy under `~` | Same shape (`vn_21f00619`) — DB + vault copy only under NM_HOME |
| `CostTracker()` + `track` | `1400` — ledger under `~` | `1400` — ledger only under NM_HOME |
| `DraftQueue()` + `create_draft` | draft created — DB under `~` | Same shape — DB only under NM_HOME |
| `LeadStore()` + `add_trigger` | `trig_2c22a2fa` — DB under `~` | Same shape (`trig_b81192b7`) — DB only under NM_HOME |
| `EvergreenQueue()` + `add` | id returned — DB under `~` | Same shape — DB only under NM_HOME |
| `VoiceProfile().save()` | saved under `~` | saved only under NM_HOME |
| files under NM_HOME | `['src.wav']` only (the probe's own source wav) | all nine defaults' files |
| files under fake HOME | all nine defaults' files | `[]` (none) |

The base run proves the defect end to end: with `NM_HOME`
isolated, every social default still resolved under `~` (in the
real world, the real home — here the sacrificial stand-in, so the
real home was never touched).

### Case 2 — NM_HOME unset (default must not move)

Before and after, identical for all nine paths:
`profiles._DEFAULT_DB` =
`<HOME>/.nomorals/social/profiles.db` =
`nm_path("social", "profiles.db")`, and likewise
`voice_intros`, `voice_notes.db`, `voice_notes`,
`whatsapp_cost.db`, `social_drafts.db`, `leads.db`,
`voice_profile.json`, `evergreen.db` under `<HOME>/.nomorals/`.
The default location is unchanged when `NM_HOME` is unset
(`ALL_SEAM_MATCH: True` in both runs).

### Case 3 — laziness (after only): NM_HOME moved AFTER import

Imported with `NM_HOME=A`, then set `NM_HOME=B` post-import: all
nine defaults follow B, not A, and fresh default constructions
after the move write only under B (files under A: `[]` — the
import-time `voice_vault_dir()` call had created only the empty
`<A>/social/voice_intros/` directory). The base probe proves the
old shape did not move: all nine defaults stayed under `~` while
`nm_path` followed the moved home.

### Case 4 — override hook still works (after only)

`mock.patch("nomorals.social.profiles._DEFAULT_DB", <tmp>)`
still wins (patched read returns the tmp path, construction
creates the patched file, patch exit restores the lazy default);
`mock.patch` on `voice_notes._DEFAULT_VAULT` likewise
(construction uses the patched vault); a plain `setattr` on
either `_DEFAULT_DB` likewise; `del` restores the lazy default
for both. No test patch site for any social `_DEFAULT_DB` /
`_DEFAULT_VAULT` exists in the tree (grep: none — the only
`_DEFAULT_DB` patch sites are the legal ones in
`test_ten_packages_tier0.py`), but the hook keeps the slice-160
shape so any future patch site keeps working.

### Case 5 — explicit args win (after only)

`ProfileStore(db_path=<explicit>)`,
`VoiceNoteStore(db_path=<explicit>, vault_dir=<explicit>)`,
`CostTracker(db_path=<explicit>)`,
`DraftQueue(db_path=<explicit>)`,
`LeadStore(db_path=<explicit>)`,
`EvergreenQueue(db_path=<explicit>)`,
`VoiceProfile.save(path=<explicit>)` all create the explicit
files; none is the default. Explicit files created:
`d.db`, `e.db`, `l.db`, `p.db`, `vn.db`, `vp.json`, `wc.db`.

## Diagnosis — the seam, and why this shape

- `_DEFAULT_DB` / `_DEFAULT_VAULT` were module-level constants
  evaluated at import time (`os.path.expanduser("~/.nomorals/...")`,
  `profiles.py:86`, `voice_notes.py:66-67`), consumed as the
  fallback at `profiles.py:229` and `voice_notes.py:133-134` — and
  in voice_notes the constructor ALSO re-read the raw constant at
  `:135` and `:154` instead of the resolved `self._db_path`, so a
  fix that only changed `self._db_path` would not have been a fix.
  Import-time evaluation is the cause: no later `NM_HOME` change
  can move it. The fix therefore had to be "resolve lazily via the
  seam", not "recompute at import".
- The other five paths were call-time but hardcoded the same
  `~/.nomorals` literal (or `Path.home() / ".nomorals"`), so they
  ignored `NM_HOME` on every call — the same root cause one layer
  down. Each now calls the seam at call time. `voice_vault_dir()`
  is the same shape for a directory: a frozen directory default,
  fixed by resolving through the seam at call time (no
  `__getattr__` needed — it was never a module constant).
- The seam is `nomorals/core/paths.py`: `nm_home()` reads
  `NM_HOME` at call time (default `~/.nomorals`),
  `nm_path(*parts)` joins under it. Social importing
  `core.paths` (L1) is layer-clean (`test_layering.py` still
  green in the neighbour set), and `core/paths.py` imports only
  `os`/`pathlib`, so no cycle. The seam already expresses every
  social sub-path — including bare directory paths
  (`nm_path("social", "voice_notes")`,
  `nm_path("social", "voice_intros")`) — so it needed no
  extension, and no second home-resolution helper was invented.
- Consumers of the constants (tree-wide grep): only the two
  modules themselves. No test patch site exists.
- The store/chat/tick paths touch the DBs and vaults only through
  the resolved paths — no behaviour change beyond the path (probe:
  create / intro / note / track / draft / trigger / evergreen /
  save shapes identical before/after).

## What changed

| File | Change |
|---|---|
| `nomorals/social/profiles.py` | Import-time `_DEFAULT_DB` constant replaced by `_default_db_path()` (lazy, via `nm_path("social", "profiles.db")`, honouring a reassigned `_DEFAULT_DB` first) + PEP 562 module `__getattr__` for `_DEFAULT_DB` (precedent: `nomorals/books/outline.py:34`, as used in slices 160–164); `__init__` uses `db_path or _default_db_path()`; `voice_vault_dir()` resolves via `nm_path("social", "voice_intros")`; `from ..core.paths import nm_path` added. Default when `NM_HOME` is unset is byte-identical to before. |
| `nomorals/social/voice_notes.py` | Same shape for both constants: `_default_db_path()` via `nm_path("social", "voice_notes.db")` + `_default_vault_dir()` via `nm_path("social", "voice_notes")` + PEP 562 module `__getattr__` for both names; `__init__` uses `vault_dir or _default_vault_dir()` / `db_path or _default_db_path()`; `:135` and `:154` now use `self._db_path` (single resolution point — all three DB uses agree). |
| `nomorals/social/whatsapp_cost.py` | `CostTracker.__init__` default → `db_path or str(nm_path("whatsapp_cost.db"))`; `from ..core.paths import nm_path` added. |
| `nomorals/social/drafts.py` | `_db_path()` default → `nm_path("social_drafts.db")`; `from ..core.paths import nm_path` added. |
| `nomorals/social/leads.py` | `_default_db()` → `nm_path("social", "leads.db")` (the local `from pathlib import Path` is gone with it); `from ..core.paths import nm_path` added. The `:memory:` fallback is unchanged. |
| `nomorals/social/voice.py` | `voice_profile_path()` → `nm_path("social", "voice_profile.json")`; `_home_db(name)` → `nm_path("social", name)`; `from ..core.paths import nm_path` added. |
| `tests/test_profiles.py` | New `test_default_db_and_voice_vault_honour_nm_home`: NM_HOME set after import → profiles DB + voice-intros dir resolve under it; default construction + create + voice-intro write only there; explicit `db_path` wins; defaults unchanged when `NM_HOME` is unset. |
| `tests/test_social_voice_notes_failures.py` | New `test_default_db_and_vault_honour_nm_home`: same pin for the voice-notes DB + vault (default construction + note write only there; explicit `db_path`/`vault_dir` win; unset unchanged). |
| `tests/test_whatsapp_cost.py` | New `test_default_db_honours_nm_home`: CostTracker default under NM_HOME, `track` writes only there, explicit `db_path` wins, unset unchanged. |
| `tests/test_drafts.py` | New `test_default_db_honours_nm_home`: `_db_path(None)` + default `DraftQueue()` write under NM_HOME, explicit wins, unset unchanged. |
| `tests/test_leads.py` | New `test_default_db_honours_nm_home`: `_default_db()` + default `LeadStore()` write under NM_HOME, explicit wins, unset unchanged. |
| `tests/test_creator_voice.py` | New `test_default_paths_honour_nm_home`: `voice_profile_path()` + `_home_db("evergreen.db")` under NM_HOME, `EvergreenQueue()` + `VoiceProfile.save()` write only there, explicit wins, unset unchanged. |
| `tests/test_social_failures.py` | `test_converted_default_db_records_and_returns_memory` re-pinned to the seam (see below). |
| `tests/test_telegram_dm_loop.py` | `split_homes` / `split_homes_broken_store` fixtures now point `NM_HOME` at the same temp home as `HOME` (see below). |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,232 → **53,238** (+6 new tests), total lines 2,259,839 → **2,260,057**, `nomorals/` lines 1,471,628 → **1,471,681**; files unchanged (2,555 test files, 5,862 files, 3,280 `nomorals/` files). Date/branch → 2026-12-18 `feat/games-classes-improve-slice165`. |
| `docs/CAPS_SWEEP_SLICE165.md` | This doc. |

No `.py` file was added or removed between regen and commit.

### The new tests — fail-on-base verified

All six new tests were run in a pristine base extraction
(`git archive e421cebf`, `~/workspace/cap-sweep-scratch/s165/base-wt`,
only the six new test files copied in): they FAIL there
(every default resolves under `~`, not the tmp `NM_HOME`) and
PASS after the fix (`newtests_base.txt` / `newtests_after.txt`).

### The re-pinned test — `test_converted_default_db_records_and_returns_memory`

The first after-run surfaced it as a new failure (see below): the
test patched `Path.home` to raise `OSError` and expected
`leads._default_db()` to fall back to `":memory:"`. After the fix
`_default_db()` resolves home through the seam (`nm_path`), which
never calls `Path.home()`, so the injected failure never fired.
Re-pinned to the seam at the same strength (slice-162
`test_db_path_owner_scoped` shape): the failure is now injected
by patching `leads_mod.nm_path` to raise `OSError`
(`raising=False`); the assertions are unchanged — the fallback
value `":memory:"` and the recorded site `["leads.default_db"]`.
No assertion weakened: the test still proves a home-resolution
failure records and falls back. The re-pinned test FAILS on
pristine base (the assertion at `test_social_failures.py:372` —
on base, patching `nm_path` is inert, so `_default_db()` returns
a real path, not `":memory:"`) and PASSES after
(`three_base_alone.txt` / `three_after_alone.txt`).

### The fixture update — `split_homes` / `split_homes_broken_store`

The first after-run also surfaced
`test_override_reply_is_claimed` as a new failure: the fixture
points `HOME` at a fresh temp dir per test "so DraftQueue's
Path.home() path stays in tmp" — i.e. each test got a fresh,
empty draft queue. After the fix the queue resolves through the
`NM_HOME` seam, which the fixture did not isolate, so the queue
was shared across tests in the run: an earlier test's draft made
"post this" attempt a real post ("post failed: no connected
accounts to publish to") instead of asking "what should I post?".
Both fixtures now also point `NM_HOME` at the same temp home as
`HOME`, restoring the per-test fresh empty queue the tests were
written against; the docstrings say why. On base the added
`NM_HOME` line is inert (base production ignores it), and the
test passes alone at base — the failure was purely the
shared-queue interaction introduced by the seam move, not a
production behaviour change.

## Before / after

### Social organ tests (49 files)

Every test file importing `nomorals.social.profiles`,
`nomorals.social.voice_notes`, `nomorals.social.whatsapp_cost`,
`nomorals.social.drafts`, `nomorals.social.leads` or
`nomorals.social.voice` (union enumerated from the tree;
`test_mongo_p5.py` also imports them and is run separately as
the seam lane below).

| | before | after (final) |
|---|---|---|
| collected | 1031 | **1037** (+6 new tests) |
| passed / failed / skipped | 983 / 46 / 1 (46 failed + 1 error) | **989 / 46 / 1 — same 46 pre-existing failures + 1 error, failure set identical** |

The 46 failures + 1 error are pre-existing at base, same test
names before and after (verified by diffing the FAILED/ERROR
lists: `FAILURE-SETS-IDENTICAL`). They cluster in
button/board/UI tests (`test_board_button_taps.py` 14,
`test_ws3p2_draft_review.py` 7, `test_mediaorgans_wiring.py` 4,
`test_draft_button_taps.py` 4, `test_whatsapp_button_forms.py`
3, …) and are unrelated to home paths — e.g.
`test_board_button_taps.py` alone at base reproduces its 14
failures exactly (41 tests, 14 failures, `board_alone_base.txt`).

#### First after-run: three new failures, all three resolved

The first after-run (`social_after.txt`, 1037 tests, 986
passed / 49 failures) showed three failures not in the baseline; none was
left standing:

| Failure | Cause | Resolution |
|---|---|---|
| `test_social_failures.py::test_converted_default_db_records_and_returns_memory` | Real: the test injected a home failure via `Path.home`, which the seam no longer consults | Re-pinned to the seam (above); passes alone after, fails on base |
| `test_telegram_dm_loop.py::test_override_reply_is_claimed` | Real interaction: the fixture isolated the queue via `HOME`; the queue now resolves via `NM_HOME`, shared across the run | Fixtures point `NM_HOME` at the temp home (above); passes alone after and in the final combined run |
| `test_board_button_taps.py::RunsTapTests::test_open_tap_matches_typed` | Pre-existing timing flake, not a regression: it compares tap vs typed output embedding a process-uptime value (`6101.3` vs `6101.4`, `7294.2` vs `7294.3`) | Proved alone at base: FAILS alone at base (`three_base_alone.txt`), passes alone after (`three_after_alone.txt`), passes in the final combined run — outcome varies by run context independent of the code change |

The first after-run was therefore superseded by the final
combined re-run (`social_after2.txt` / `.xml`, 1037 tests,
989 passed / 46 failed / 1 error / 1 skipped). Note: an intermediate re-run of that final
verification was killed by a runtime restart mid-run (no
junitxml, ~20% through); per the slice rules the WHOLE
verification was re-run from scratch with fresh homes, and the
numbers above are from that clean re-run — no partial run is
reported as complete.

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

### Social seam lane — `test_mongo_p5.py`

| | before | after |
|---|---|---|
| collected | 478 | 478 |
| passed / failed / skipped | 10 / 0 / 468 | **10 / 0 / 468 — identical** |

### Own / touched test files (full-file counts, from the organ XMLs)

| file | before | after |
|---|---|---|
| `tests/test_profiles.py` | 23, 0 failures | **24, 0 failures** (+1 pin) |
| `tests/test_social_voice_notes_failures.py` | 5, 0 failures | **6, 0 failures** (+1 pin) |
| `tests/test_whatsapp_cost.py` | 27, 0 failures | **28, 0 failures** (+1 pin) |
| `tests/test_drafts.py` | 39, 0 failures | **40, 0 failures** (+1 pin) |
| `tests/test_leads.py` | 30, 0 failures | **31, 0 failures** (+1 pin) |
| `tests/test_creator_voice.py` | 26, 0 failures | **27, 0 failures** (+1 pin) |
| `tests/test_social_failures.py` | 48, 0 failures | **48, 0 failures** (re-pin, no count change) |
| `tests/test_telegram_dm_loop.py` | 15, 1 failure + 1 error | **15, 1 failure + 1 error — identical** (pre-existing `test_group_command_answered_once_across_surfaces` failure + `test_group_bot_post_observation_resolves_deferral` error) |
| `tests/test_stale_numbers.py` (7 tests, full file, after census regen) | — | **7/7 pass** |

### Ruff on touched files

14 files (6 production + 8 test):

- Production files, before (base blobs, slice-161/162/163/164
  lesson — compared against the base blob, not just the worktree
  before-run, and the two agree): **19 errors**, all pre-existing
  (UP035 ×3, I001 ×3, SIM105 ×2, SIM211 ×2, F401 ×2, F841 ×2,
  E741 ×2, SIM108 ×1).
- Production files, after: **19 errors, identical code multiset**
  — nothing new (line numbers shifted by the added lines only).
- All 6 new-pin test files + the 2 fixed test files, base blobs
  vs after: **37 errors total across the 12 checked files**
  (11 F841, 7 I001, 7 F401, 4 E741, 3 UP035, 2 SIM211, 2 SIM105,
  1 SIM108) — identical code multiset before and after; the two
  fixture/re-pin files alone: 4 E402 + 1 I001, identical. No
  finding touches any changed line or the new tests.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s165/nm_home_doctor`), run from
inside the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s165/tmp`.

- Exit code: **0**, single attempt, ~225 s (~3.8 min, 00:21:23 →
  00:25:08 UTC), captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 74.0GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–164. The 8 ✗ are all "not provisioned/installed
  on this machine yet — provisions on demand" items (php-web,
  temurin-jdk, ghidra-headless, unblob, binwalk, tshark, frida,
  gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s165/doctor.log`.

## Leftovers

- Same `_DEFAULT_DB` import-time-freeze shape in other organs
  (slice 160's list, minus social now done:
  `travel/watchers.py`, `travel/whitelabel.py`,
  `triggers/saved_search.py`). Same fix shape applies per organ
  (lazy `_default_db_path()` via `nm_path` + PEP 562 `__getattr__`
  so existing patch sites keep working); each organ is its own
  slice — not sprawled into here.
- `nomorals/tools/` files with their own `~/.nomorals` fallbacks
  (noted in slices 161/162) remain outside this slice's scope.
- `social/pairing.py` / `social/pairing_web.py` use `Path.home()`
  as the default `home` for the node/PHP binary ladder — runtime
  discovery, not a `.nomorals` data-home default; if the ladder
  should ever honour `NM_HOME` it is a separate decision, not
  this slice's defect.
- `social/wa_provisioner.py:232` uses `Path.home() / ".devon" /
  "whatsapp-sessions"` — the `.devon` home, not `.nomorals`;
  out of this slice's seam scope.
- `test_board_button_taps.py::RunsTapTests::test_open_tap_matches_typed`
  is a pre-existing timing flake (tap vs typed output embeds a
  process-uptime value that differs between the two runs); it
  fails alone at base and passes/fails by run context. Fixing
  the comparison (e.g. normalising the uptime) is a test-hygiene
  follow-up, not this slice's defect.
- The 46 pre-existing social-organ failures (button/board/UI
  tests, unrelated to home paths) remain; none was introduced or
  fixed here.
- `test_stale_numbers.py` was failing at base (stale census) and
  is green after this slice's regen; the next slice that moves a
  census number must regen again with the same one-step command.

## Files changed

- `nomorals/social/profiles.py` — lazy default DB via `nm_path`
  + PEP 562 `__getattr__` for `_DEFAULT_DB`; `voice_vault_dir()`
  via the seam.
- `nomorals/social/voice_notes.py` — same shape for `_DEFAULT_DB`
  and `_DEFAULT_VAULT`; constructor now uses `self._db_path`
  consistently (`:135`/`:154` fixed).
- `nomorals/social/whatsapp_cost.py` — CostTracker default via
  the seam (slice 163 leftover, closed here).
- `nomorals/social/drafts.py`, `nomorals/social/leads.py`,
  `nomorals/social/voice.py` — same organ-family defaults via
  the seam.
- `tests/test_profiles.py`, `tests/test_social_voice_notes_failures.py`,
  `tests/test_whatsapp_cost.py`, `tests/test_drafts.py`,
  `tests/test_leads.py`, `tests/test_creator_voice.py` — 6 new
  NM_HOME pinning tests.
- `tests/test_social_failures.py` — one test re-pinned to the seam.
- `tests/test_telegram_dm_loop.py` — two fixtures point `NM_HOME`
  at the temp home.
- `README.md`, `docs/SUITE_RUNTIME.md` — census regen.
- `docs/CAPS_SWEEP_SLICE165.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s165/` —
  `probe_before.py` / `probe_before.txt` (base reproduction),
  `probe_after.py` / `probe_after.txt` (laziness + hook + explicit),
  `probe_unset.py` / `probe_unset_base.txt` /
  `probe_unset_after.txt` (NM_HOME-unset case),
  `realhome_before.txt` / `realhome_after_probe_before.txt` /
  `realhome_after_probe_after.txt` / `realhome_after_all.txt`
  (real-home snapshots — untouched),
  `social_files.txt` / `social_files_nmongo.txt` (49-file organ set),
  `social_before.txt` / `social_before.xml` (1031: 983/46/1),
  `social_after.txt` / `social_after.xml` (1037: 986/49/1 —
  intermediate run, superseded: 3 new failures, all resolved),
  `social_after2.txt` / `social_after2.xml` (1037: 989/46/1,
  final — the first attempt was killed by a runtime restart
  mid-run and re-run whole from scratch),
  `fail_before.txt` / `fail_after.txt` / `fail_after2.txt`
  (FAILED/ERROR list diffs — final set identical to baseline),
  `board_alone_base.txt` / `board_alone_base.xml` (41: 14
  failures alone at base),
  `three_after_alone.txt` / `three_after_alone.xml` (3 fixed
  tests pass alone after),
  `three_base_alone.txt` / `three_base_alone.xml` (re-pinned
  leads test fails on base; tap test fails alone at base;
  override test passes alone at base),
  `neighbours_before.txt` / `neighbours_before.xml` (249: 248/0/1),
  `neighbours_after.txt` / `neighbours_after.xml` (249: 248/0/1),
  `mongo_before.txt` / `mongo_before.xml` (478: 10/0/468),
  `mongo_after.txt` / `mongo_after.xml` (478: 10/0/468, identical),
  `newtests_after.txt` / `newtests_after.xml` (6 new tests pass),
  `newtests_base.txt` / `newtests_base.xml` (6 new tests fail on base),
  `ruff_baseblobs.txt` / `ruff_before.txt` (6 prod files: 19 errors),
  `ruff_after.txt` / `ruff_base_all.txt` /
  `ruff_after_concise.txt` / `ruff_base_codes.txt` /
  `ruff_after_codes.txt` (12 files: 37 errors, identical codes),
  `ruff_fixt_base.txt` / `ruff_fixt_after.txt` (2 fixed test files:
  4 E402 + 1 I001, identical),
  `profiles_base.py` / `voice_notes_base.py` /
  `whatsapp_cost_base.py` / `drafts_base.py` / `leads_base.py` /
  `voice_base.py` / `test_profiles_base.py` /
  `test_social_voice_notes_failures_base.py` /
  `test_whatsapp_cost_base.py` / `test_drafts_base.py` /
  `test_leads_base.py` / `test_creator_voice_base.py` /
  `test_social_failures_base.py` / `test_telegram_dm_loop_base.py`
  (base blobs for the ruff checks),
  `stale_after.txt` / `stale_after.xml` (7/7),
  `regen.txt` (live census numbers),
  `doctor.log` (exit 0, ~225 s),
  `nm_home_doctor/` (fresh doctor home),
  `fakehome*` + `nmhome*` (sacrificial probe/pytest homes),
  `base-wt/` (pristine-base extraction at `e421cebf` used for the
  fail-on-base checks), `tmp/` (pytest TMPDIR).
