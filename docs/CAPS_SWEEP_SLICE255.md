# Caps sweep — slice 255: fix the `_build_hunter()` vault-locked RuntimeError on a fresh home

## What this slice did

Fixes the long-standing queue item slice 194 left behind
(`docs/CAPS_SWEEP_SLICE194.md`: "`_build_hunter()` still raises
`RuntimeError` (credential vault locked — pre-existing,
unrelated)"). On a fresh home — no vault, no owner credential at
hand — both `_build_hunter()` copies
(`nomorals/tools/deals.py:97`, `nomorals/tools/price_history.py:113`)
caught the vault's typed `VaultLockedError` and re-raised it as a
bare `RuntimeError`, crashing every hunter action: the `deals`
tool's `hunt` / `flash` / `deal_alerts` / `price_history` actions
and the price-history fetcher's URL path (`price_watch` on a URL).

The fix is the fresh-home side, not honest degradation: the
hunter never reads its account manager, so a locked vault must
not gate it at all. Both builders now fall back to
`NaijaDealHunter(None, db)` when the vault is locked, and
`NaijaDealHunter.__init__` honestly accepts
`account_manager: AccountManager | None`. When a credential IS
available the vault still opens first and the real
vault-backed `AccountManager` is passed, exactly as before. No
vault is created, no lock is bypassed, no credential is
invented, no guard/cap/policy weakened. Two regression tests
pin both sides.

Worktree `~/workspace/nomorals-2.0-gc-s255`, base `d9daff8a`
(slice 254 head), branch `feat/games-classes-improve-slice255`,
venv `~/.venv-s10` (verified `nomorals.__file__` is the worktree
copy on every probe and pytest run — the probes assert it, and
`PYTHONPATH=<worktree>` was set from inside the worktree for
every run). `TMPDIR=~/workspace/cap-sweep-scratch/s255/tmp`.
Probes ran with isolated `HOME`/`NM_HOME` (`env -i`); plain
runs used the real home (leaks moved, not deleted — see
Real-home note).

## Triage — the failure on the pristine base

### What `_build_hunter` is

Two copies of the same lazy builder, one per tool surface:

- `nomorals/tools/deals.py:82` — builds the `NaijaDealHunter`
  behind `_get_hunter()`, reached by the `deals` tool's
  `hunt` / `flash` / `deal_alerts` / `price_history` actions.
- `nomorals/tools/price_history.py:98` — builds the same hunter
  behind that tool's `_get_hunter()`, reached by
  `build_fetcher()`'s URL path (a product URL goes through the
  hunter's `get_price_detail`; a search phrase goes through the
  engine instead and never touches the hunter).

Both build a shopping `Database` under `$NM_HOME/shopping.db`
(the slice-194/195 home seam), then call
`open_vault(db, context=..., actor=...)` and wrap the result in
`AccountManager(vault)` for `NaijaDealHunter(...)`. Neither
surface is a boot path — the crash fires on a user command
(`deals(action="hunt")`, `price_watch` on a URL) on a fresh
home, not at startup.

### Mechanism, pinned to a line

On a fresh home there is no vault at all: no wraps, no
credential rows, no seal baked (`owner.seal_configured()` is
`False` in this checkout), no `NM_VAULT_PASSPHRASE`, no power
key, nothing presented. `CredentialVault.unlock`
(`nomorals/accounts/vault.py:469`) resolves zero available
credentials, takes route 3 (brand-new vault, owner credential
only), finds no `owner_seal` / `power_key` available, and
raises `VaultLockedError` at `vault.py:634`. That error is typed
(`code = "storage.vault_locked"`) and its message names every
source checked.

The bug is the re-raise, one line per copy:

- `nomorals/tools/deals.py:97-102` — `except VaultLockedError
  as exc: raise RuntimeError(f"Deal hunter needs the credential
  vault.\n{exc}\nOr call init_deal_hunter() ...") from exc`
- `nomorals/tools/price_history.py:113-118` — the same shape
  ("Price history needs the credential vault. ... Or call
  init_price_history_tool() ...").

The typed error, which a caller could handle, becomes a bare
`RuntimeError` escaping the tool call as a crash.

### Why the fresh-home side is the correct side

Three facts, all read from the code, decide it:

1. **`NaijaDealHunter` never reads its account manager.**
   `grep` over `nomorals/` and `tests/` finds exactly one write
   (`naija_deals.py:272`, `self.account_manager =
   account_manager`) and one test read
   (`test_pass74_vault_converge.py:194`,
   `hunter.account_manager.vault` — the credentialed path). No
   hunter method — `find_deals`, `find_flash_sales`,
   `track_product`, `check_alerts`, `get_user_alerts`,
   `price_history`, `get_price_detail` — touches it. The
   hunter's work is the local DB plus public web scraping.
2. **The integration's own factory already passes `None`.**
   `naija_deals.py:1012-1014` (`register()`): `account_manager
   = getattr(context, "account_manager", None)` then
   `NaijaDealHunter(account_manager, db)`. A context with no
   manager already yields a `None`-manager hunter in
   production.
3. **The vault gate therefore protects nothing here.** The
   hunter opens no credential and stores none. Building it
   without an account manager weakens no vault protection: the
   vault is still opened whenever a credential is at hand, and
   the fallback creates no vault, invents no credential, and
   bypasses no lock — `open_vault` is still attempted first and
   only its failure takes the fallback.

So the fix is "the fresh-home path works", not "degrade
honestly": the hunter is genuinely vault-independent, and the
`RuntimeError` was a spurious gate, not a guard.

### Reproduction on the pristine base

Probe `~/workspace/cap-sweep-scratch/s255/probe_fresh_home.py`
(fresh isolated `HOME` + `NM_HOME`, `env -i`, no vault env
vars, `_lazy_context = None`, asserts `nomorals.__file__` is
the worktree copy). Before, on base `d9daff8a`:

```text
checkout OK: .../nomorals-2.0-gc-s255/nomorals/__init__.py
HOME: .../s255/tmp/fresh_home_base
NM_HOME: .../s255/tmp/fresh_nm_base
deals._build_hunter: RuntimeError -> Deal hunter needs the credential vault.
price_history._build_hunter: RuntimeError -> Price history needs the credential vault.
FRESH-HOME HUNTER RAISES
```

After the fix, same probe, same fresh-home shape:

```text
deals._build_hunter: OK hunter=NaijaDealHunter account_manager=None
price_history._build_hunter: OK hunter=NaijaDealHunter account_manager=None
find_deals(vendors=[]) -> []
check_alerts() -> []
price_history() -> PriceHistory(product_url='https://example.invalid/x', vendor='unknown', prices=[], ...)
deals(action=hunt) -> {'action': 'hunt', 'count': 0, 'deals': '<0 deals>'}
FRESH-HOME HUNTER WORKS
```

The `hunt` count is 0 because this cell's vendor fetches fail
on SSL (`<urlopen error [SSL: WRONG_VERSION_NUMBER]>`,
per-vendor, caught inside `find_deals` — the pre-existing
graceful per-vendor failure, not the vault path). The point the
probe proves is the vault gate is gone: the hunter builds and
every DB-backed op answers on a fresh home.

## Fix

- `nomorals/tools/deals.py` — `_build_hunter()`: on
  `VaultLockedError`, log at info and `return
  NaijaDealHunter(None, db)` instead of raising `RuntimeError`.
  The vault-open path above it is unchanged.
- `nomorals/tools/price_history.py` — `_build_hunter()`: the
  same fallback; plus a module-level `_log =
  get_logger(__name__)` (the module had no logger).
- `nomorals/integrations/naija_deals.py` —
  `NaijaDealHunter.__init__`: `account_manager: AccountManager`
  → `AccountManager | None`, with a docstring recording that
  no hunter method reads it and the registry factory already
  passed `None`. This makes the already-real `None` path honest
  in the type; no behaviour change in the hunter itself.
- `tests/test_gapfix_camel.py` — two new tests (next section).

No other file touched. The picklist floor semantics are
untouched (`picklist.py:825` contradicting-artist floor is
deliberate owner-reported protection; bare-title-repost /
cover-by-different-artist shapes remain an owner behaviour
decision — not this slice's scope).

### Regression tests

Both in `tests/test_gapfix_camel.py`, beside the slice-194/195
`_build_hunter` NM_HOME pins, both on a real (unmocked) vault
against an isolated `HOME`/`NM_HOME` with the vault env vars
explicitly unset:

- `test_build_hunter_fresh_home_needs_no_vault` — both
  builders return a hunter with `account_manager is None`;
  `find_deals(vendors=[])`, `check_alerts()` and
  `price_history(...)` all answer off the DB with no network
  and no vault; tool level, `deals(action="deal_alerts")`
  returns `{"action": "deal_alerts", "count": 0, "alerts": []}`
  instead of raising; only the shared `shopping.db` exists
  under the fresh `NM_HOME` (no vault was created).
- `test_build_hunter_price_history_uses_vault_when_credentialed`
  — with `NM_VAULT_PASSPHRASE` opening a passphrase-created
  vault, `price_history._build_hunter` still passes the real
  vault-backed `AccountManager` (`account_manager.vault is not
  None`). The fallback must not become the always-path; the
  deals side of the same pin already lives in
  `test_pass74_vault_converge.py::test_deals_build_hunter_power_key_only`.

### Negative control (base blobs, never `git stash`)

Base blobs of all four touched files were restored with `git
show d9daff8a:<file>` (the fix saved to scratch first, then
restored byte-identical after). On the base:

- The same probe raises the `RuntimeError` on both builders
  (captured in `s255/probe_before.txt`).
- With only the test file restored on top of base production
  code, `test_build_hunter_fresh_home_needs_no_vault` FAILS
  with exactly `RuntimeError: Deal hunter needs the credential
  vault.` from `deals.py:98`, its `VaultLockedError` cause
  listing the fresh-home checks (seal not configured, no
  credential). The credentialed test passes on base, as it
  should — it does not depend on the fix.
- After restoring the fix, `git diff` is exactly the fix
  (reviewed in full before the after-runs; no other file
  differs from base).

## Before / after

Counts are `tests / failures / errors / skipped` from the
junitxml `<testsuite>` attributes; failure sets from
`failset.py`. Before = base `d9daff8a` (base blobs restored in
the worktree); after = the fix. At most 3× plain + 1× isolated
per side for full sets; no run was started while edits were
landing — all edits were final before the baselines except the
one-line ruff import reorder in the new test (see Ruff), which
was re-verified alone afterwards.

### Target tests (alone, plain and isolated)

| run | result |
| --- | --- |
| `test_build_hunter_fresh_home_needs_no_vault` + `test_build_hunter_price_history_uses_vault_when_credentialed`, alone, plain, after (`alone_after_new`) | 2 passed, exit 0 |
| same two, alone, isolated, after (`alone_after_new_iso`) | 2 passed, exit 0 |
| same two, alone, plain, after the ruff reorder (`alone_after_new2`) | 2 passed, exit 0 |
| same two, alone, isolated, after the ruff reorder (`alone_after_new2_iso`) | 2 passed, exit 0 |
| fresh-home test alone on base production code (negative control, `alone_negctrl`) | 1 failed (the `RuntimeError`), 1 passed (credentialed test) |

### Touched files in full

The three production files are covered by the commerce organ
below through `test_gapfix_camel.py` (in the commerce 14): the
two new tests in it pass there (commerce after is 300
collected = 298 + 2, both passing). The deals builder's
credentialed path — the `open_vault` success branch the fix
leaves untouched — is pinned by
`test_pass74_vault_converge.py::ConvergedSitesTests::test_deals_build_hunter_power_key_only`,
run alone on the fixed tree together with the no-credential
honesty pin (`NoCredentialHonestyTests::test_services_instance_raises_vault_locked_not_typeerror`):
2 passed, exit 0 (`alone_after_pass74`). Neither
`test_gapfix_camel.py` nor `test_pass74_vault_converge.py` is
among the picklist 20 files, so neither was re-run in full as
part of the picklist batch.

### Picklist-exercising files in full (20 files, 453 collected)

| run | tests | passed | failures | errors | skipped |
| --- | --- | --- | --- | --- | --- |
| before, plain (`picklist_before`) | 453 | 453 | 0 | 0 | 0 |
| after, plain (`picklist_after`) | 453 | 453 | 0 | 0 | 0 |

Failure-set diff before→after: empty (both empty). The
time-of-day flake
`test_deadthings_music_party::test_digest_tick_publishes_busy_group_and_watermarks`
did not fire in either run — batches ran 18:34–20:55 UTC
(daytime MST), outside the small-hours window, with slice
252's frozen-clock fix in the tree. Picklist floor semantics
untouched.

### Commerce organ tests (14 files, slice 194/195 list)

| run | tests | passed | failures | errors | skipped |
| --- | --- | --- | --- | --- | --- |
| before, plain (`commerce_before`) | 298 | 293 | 5 | 0 | 0 |
| after, plain (`commerce_after`) | 300 | 295 | 5 | 0 | 0 |

Failure-set diff before→after: **empty**. The +2 collected /
+2 passed is exactly the two new tests in
`test_gapfix_camel.py`, both passing. The 5 failures are
unchanged and pre-existing (all env gaps in this cell):
`test_gapfix_camel::test_chart_deterministic`,
`test_gapfix_music_engine.TestChartFonts::test_matplotlib_rung_registers_stocked_font`,
`test_pass91_price_sources_open::test_health_loop_probes_keyless_with_real_fetches_only`,
`test_pass91_price_sources_open::test_ohlcv_outcomes_record_per_attempt`,
`test_pass91_price_sources_open::test_stale_ohlcv_bars_are_recorded_stale`
(the last three fail on `pandas is required for OHLC bars` —
no installs, out of scope).

### Social organ tests (49 files, slice-165 definition)

| run | tests | passed | failures | errors | skipped |
| --- | --- | --- | --- | --- | --- |
| before, plain (`social_before`) | 1038 | 1035 | 2 | 0 | 1 |
| before, isolated (`social_before_iso`, attempt 2) | 1038 | 1035 | 2 | 0 | 1 |
| after, plain (`social_after`) | 1038 | 1035 | 2 | 0 | 1 |
| after, isolated (`social_after_iso`) | 1038 | 1035 | 2 | 0 | 1 |

Failure-set diff before→after: **empty in both modes** (and
plain vs isolated identical within each side). The 2 failures
are the same in all four runs:
`test_small_fixes_pass4::test_crypto_rung_generates_cert_without_openssl`
and
`test_step9_bots.TestBaileysGuard::test_encrypted_backup_roundtrip`
(`cryptography` missing in this cell — no installs).

**Runtime-restart incident (reported, not hidden):** the
before-isolated social run's first attempt was killed by a
runtime restart at ~76% through (two `F`s visible in the
partial log, matching the known pair; no junitxml was written).
Per the slice rules it was re-run from scratch as attempt 2,
which completed whole: 1038:1035/2/1. The partial attempt-1 log
is kept as `runs/social_before_iso_attempt1_killed.txt`. No
partial run is presented as complete anywhere in this doc.

### Neighbours — standard 9-file set (250 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`,
`test_agency_adapters_proactive.py`,
`test_agency_authority.py`,
`test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| run | tests | passed | failures | errors | skipped |
| --- | --- | --- | --- | --- | --- |
| before, plain (`neighbours9_before`) | 250 | 249 | 0 | 0 | 1 |
| before, isolated (`neighbours9_before_iso`) | 250 | 249 | 0 | 0 | 1 |
| after, plain (`neighbours9_after`) | 250 | 249 | 0 | 0 | 1 |
| after, isolated (`neighbours9_after_iso`) | 250 | 249 | 0 | 0 | 1 |

Failure-set diff: empty everywhere (all four empty). The one
skip is `test_9_boomplay_search_live`, as expected.

## Ruff on the touched files

`ruff check` (0.17.7, `~/.venv-s10/bin/ruff`) on the four
touched files, inside the worktree, base blobs vs after, same
paths and config (base via `git show d9daff8a:<file>`
restore, fix restored after):

- Base: **105 errors** — all pre-existing in these files
  (mostly `W293` blank-line whitespace in `naija_deals.py`,
  plus `F401`, `UP045`, `SIM105`, `SIM910`, `UP037`).
- After (first pass): **106 errors** — exactly one new
  finding, `tests/test_gapfix_camel.py:749: I001 Import block
  is un-sorted or un-formatted`, in the new credentialed test
  (`from ... import ...` before `import ... as ...`).
- Fixed by reordering those three import lines to ruff's
  order (one-line move, no behaviour change). After the
  reorder: **105 errors, normalized finding set byte-identical
  to base** (line numbers shifted by the added lines only).
  No new finding.
- The two new tests were re-run alone (plain + isolated) on
  the final reordered file — both pass (see Target tests).
  The commerce after-run above was taken on the pre-reorder
  file; the reorder is import order only, and the alone
  re-runs cover the committed bytes.

## Clock ratchet

Untouched: no clock read changed, no `time.time()` /
`datetime` call added or moved. `tests/test_no_direct_clock.py`
**2/2** as part of the 9/9 stale+clock run below (exit 0).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`.../s255/nm_home_doctor`, absolute paths; `HOME` also
isolated to `.../s255/doctor_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s255/tmp`, `env -i`.

- Exit code: **0**, single attempt, ~3m50s (230.194 s),
  captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks).
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–254. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items.
- This is a health report only — no "Devon: ready" claim is
  made from it.
- Full log: `~/workspace/cap-sweep-scratch/s255/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree. The probes assert `nomorals.__file__` is the
worktree copy (and fail loudly otherwise), and the negative
control proves the pytest runs resolved the worktree copy both
ways (the fresh-home test fails on the base blob and passes on
the fix). No run resolved to the wrong checkout (the venv
editable install points at `~/workspace/nomorals-2.0`).

## Real-home note

- Snapshot before any plain run:
  `~/workspace/cap-sweep-scratch/s255/realhome_before.txt`
  (8,160 files under `~/.nomorals`).
- After all plain runs: 11 files added, 0 removed
  (`realhome_added.txt` / `realhome_removed.txt`).
- The 11 leaked files were **moved** (not deleted) to
  `~/workspace/cap-sweep-scratch/s255/realhome_leaked/`:
  `failures/museum.json` (1) and
  `social/voice_intros/prof_*.wav` (10) — test-run artifacts
  from the plain social runs.
- Final snapshot `realhome_final.txt` diffs clean against
  `realhome_before.txt`: the real home is back to its
  before-state.

## Census

Regen was required: the fix adds 2 test functions and moves
the line counts. Test functions **53,338 → 53,340** and total
lines **2,264,451 → 2,264,527** (`nomorals/` lines 1,472,398 →
**1,472,408** — the `None`-manager fallback + docstring).
Test files 2,561, total files 5,868, `nomorals/` files 3,280 —
unchanged. Regen via
`~/workspace/cap-sweep-scratch/s142/regen_census.py`; README 3
spots + `docs/SUITE_RUNTIME.md` re-pinned in the same commit, no
`.py` file added/removed between regen and commit.
`tests/test_stale_numbers.py` **7/7** after (with
`tests/test_no_direct_clock.py` 2/2, 9/9 total, exit 0). Direct
measurement: total lines **2,264,527**, test functions
**53,340**, test files 2,561, total files 5,868.

## Leftovers

- **The `hunt` path still needs live proof on the user's box.**
  In this cell the vendor fetches fail on SSL (sandbox proxy),
  so `deals(action="hunt")` returns 0 deals here with graceful
  per-vendor failures. The vault gate is gone — the hunter
  builds and answers — but a real hunt returning real deals on
  a fresh home still wants a live run on the user's box.
- **The credentialed hunter path is pinned for deals by
  test_pass74 and for price_history by the new test**, but the
  new credentialed test only covers the legacy-passphrase
  route (a passphrase-created vault opened via
  `NM_VAULT_PASSPHRASE`). The power-key / owner-seal routes
  for the price-history builder are covered by the same
  `open_vault` code the deals test already pins — no gap worth
  its own slice.
- **The remaining commerce-organ failures, unchanged by this
  slice (5 failures, 0 errors):** camel ×1, matplotlib ×1,
  pass91 ×3 (all env gaps in this cell — `pandas` missing for
  the OHLC bars).
- **The remaining social-organ failures, unchanged by this
  slice: 2 failures, 0 errors** — `cryptography` missing in
  this cell. (No installs — do not install `cryptography`.)
- **The picklist floor's ambiguous shapes** (bare-title
  reposts, covers by a different artist) remain a behaviour
  decision for the owner — untouched by this slice.
- **User-side note for the coordinator (2026-12-22 12:12 MST,
  arrived mid-slice via a MEMORY.md update):** the user ended
  the away go-ahead for anything after the current slices —
  "Stop working once the current ones you're working on is done
  and all pushed." This slice is current work; it was finished
  and committed (no push — per the slice task), and the
  go-ahead's end is flagged here rather than acted on.

## Files changed

- `nomorals/tools/deals.py` — `_build_hunter()`: locked-vault
  fallback to `NaijaDealHunter(None, db)` instead of the bare
  `RuntimeError` (+13 / −5 lines, incl. comment).
- `nomorals/tools/price_history.py` — `_build_hunter()`: same
  fallback; module-level `_log` added (+12 / −6 lines).
- `nomorals/integrations/naija_deals.py` —
  `NaijaDealHunter.__init__`: `account_manager` honestly typed
  `AccountManager | None` + docstring (+10 / −1 lines).
- `tests/test_gapfix_camel.py` — two new slice-255 tests
  (+84 lines).
- `README.md` — census re-pin (test functions 53,338 →
  53,340; total lines 2,264,451 → 2,264,527; measured branch
  slice254 → slice255), 3 spots.
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers +
  branch), 2 spots.
- `docs/CAPS_SWEEP_SLICE255.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s255/` —
  `failset.py` / `failtext.py` (junitxml extractors),
  `picklist_files.txt` / `social_files.txt` (organ file lists),
  `run_picklist.sh` / `run_commerce.sh` / `run_social.sh` /
  `run_n9.sh` / `run_alone.sh` (repeat runners),
  `runs/` (alone negctrl + after plain/iso + after-reorder
  plain/iso + pass74 credentialed/honesty pins after +
  stale+clock after + picklist before/after +
  commerce before/after + social before plain/iso + after
  plain/iso + neighbours before plain/iso + after plain/iso),
  `probe_fresh_home.py` (fresh-home repro probe),
  `probe_before.txt` / `probe_after.txt` (probe outputs),
  `ruff/` (base + after outputs, normalized diffs),
  `doctor.log`, `realhome_before.txt` /
  `realhome_after.txt` / `realhome_final.txt` (real-home
  snapshots) + `realhome_added.txt` + `realhome_removed.txt` +
  `realhome_leaked/` (the 11 moved files),
  `fixed/` (negative-control restore source),
  `tmp/` (pytest TMPDIR, emptied at the end). The isolated-home
  dirs (`iso_home_*`, `iso_nmhome_*`, `fresh_home_*`,
  `fresh_nm_*`, `doctor_home`, `nm_home_doctor`) were deleted
  at the end, keeping only the logs listed above.
