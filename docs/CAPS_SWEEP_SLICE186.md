# Caps sweep — slice 186: the slice-185 leftover — pin down the slots flake `test_fresh_table_bets_and_spins_in_one_command`

## What this slice did

The slice-185 leftover, settled with evidence and fixed at the cause:
the plain neighbour after-run failed
`test_slots_quickstart.py::SlotsQuickstartDmTests::test_fresh_table_bets_and_spins_in_one_command`
once — `AssertionError: 980 not found in (300, 500, 780, 1380, 2380,
20380)`. The diagnosis is **class (a): the test's enumerated totals
are incomplete** — 980 is a legitimate payout the test fails to list,
and 20380 (which it does list) is unreachable. The probe below drives
the real quickstart path for every outcome class and prints the true
reachable set: **{300, 500, 780, 980, 1380, 2380, 20400}**. The fix is
test-side only — one line in `tests/test_slots_quickstart.py`: the
tuple becomes `(300, 500, 780, 980, 1380, 2380, 20400)`, with a comment
deriving each total from the paytable. No production code touched, no
assertion weakened (the enumeration is widened to the TRUE set, at the
same strength — the test still proves a fresh table's bet-and-spin
settles correctly), no test skipped or deleted, no new test added.
Classification: **test-enumeration defect, fixed at the cause** — the
payout computation is correct; the test's model of it was wrong.

Worktree `~/workspace/nomorals-2.0-gc-s186`, base `c2b41686`
(slice 185 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and
pytest run — see the editable-install trap note in slice 181).
`TMPDIR=~/workspace/cap-sweep-scratch/s186/tmp`. All probes, loops,
scripts and logs live under `~/workspace/cap-sweep-scratch/s186/`
(`probe_payouts.py`, `repro_loop.py`, `repro_deterministic.py`,
`before.sh`, `after.sh`, `runs/`, `logs/`).

## Diagnosis — the payout arithmetic, proven by probe

### The paytable (production code, untouched)

`nomorals/games/games/casino.py::SlotsGame.THEME_MULTS =
(2, 3, 3, 5, 3, 10, 100)` — index 0 🍒 pays 2x, 1 🍋 pays 3x,
2 🍊 pays 3x, 3 🔔 pays 5x, 4 ⭐ pays 3x, 5 7️⃣ pays 10x,
6 💎 pays 100x (`casino.py:952-953`). The test's comment — and its
tuple — only knew the 2x/5x/10x/100x lines: whoever wrote it
(slice 107, `4ccfd5fb`, "re-pin slots/wager tests to the real 🪙
settle format") read the `rules` text ("cherries 2x, bars 5x,
sevens 10x... JACKPOT 100x"), which never mentions the 3x symbols,
and missed `THEME_MULTS` entirely. The three 3x symbols are the
flake: P(🍋³) + P(🍊³) + P(⭐³) = 0.2³ + 0.2³ + 0.1³ = **0.017 per
spin** — rare enough to pass alone and in most combined runs,
common enough to fail once in a neighbour set.

The spin itself is genuinely random per room, not seedable by the
test: `engine.start` opens a provably-fair table whose server seed
is `secrets.token_bytes(32)` (`nomorals/games/fairness.py:124`),
and `_fair_reel` draws from that HMAC stream (`casino.py:1013-1018`).
`Room.seed` (`base.py:82`, `random.randrange(2 ** 31)`) only feeds
the fallback stream used when `state["fair"]` is `None` — which is
what the test file's `force_reels` helper does. No predecessor
state leaks into it: each run builds a fresh engine, fresh
`:memory:` DB and fresh fair table (`setUp`), and the failure
reproduces with the test run in total isolation (see below), so
classes (b) — unseeded RNG asserting a specific outcome — and
(c) — state leak — are both excluded by construction: the test
does not assert a specific outcome, it asserts membership in a
set, and the set was wrong. Class (d) — production bug — is
excluded by the probe: every payout the code returns matches the
paytable exactly (600 for a 3x triple on a 200 stake, 20000 for
diamonds), and the wallet rows reconcile to the coin balance in
every probed run.

### The wallet math per outcome (bet 200, seed 500)

`wager_settle` credits `escrow + net` where `net = payout - bet`
for a win (`casino.py:1180-1184`); a win also completes First Blood
(`quest:slots-generic-wins-1`, +80 — `nomorals/games/game_quests.py:172`,
generic quests, first win of the season); a diamonds triple also
pays the progressive pot via `_record_jackpot`
(`nomorals/games/deepening.py:822-840`): the spin's contribution
(`max(1, 200 // 10) = 20`) is added to the pot and the whole pot is
then paid — on this test's fresh DB the pot is exactly 20.

| Outcome | Payout leg | Quest | Jackpot | Total |
|---|---|---|---|---|
| loss (all distinct) | 0 | — | — | 300 |
| two-match (break even) | +200 | — | — | 500 |
| 🍒³ 2x | +400 | +80 | — | 780 |
| 🍋³ / 🍊³ / ⭐³ 3x | +600 | +80 | — | **980** |
| 🔔³ 5x | +1000 | +80 | — | 1380 |
| 7️⃣³ 10x | +2000 | +80 | — | 2380 |
| 💎³ 100x | +20000 | +80 | +20 | **20400** |

The old tuple `(300, 500, 780, 1380, 2380, 20380)` is wrong twice:
980 missing, and 20380 unreachable — a diamonds triple always
carries the extra 20 pot coins on a fresh table, so the true
diamonds total is 20400 (P = 1e-6 per spin, which is why it never
showed up as a flake).

### The probe (`probe_payouts.py`)

Two parts, both against the worktree copy (guarded by
`nomorals.__file__`):

- **Analytic:** all 7³ reel combos through `THEME_MULTS` + the
  settle rules → distinct totals `[300, 500, 780, 980, 1380, 2380,
  20400]`.
- **Empirical:** the exact quickstart entry (`/slots 200` via the
  test's own `call_game`/`make_engine`) with the fair table rigged
  per outcome class — `fairness.init_table` patched to a chosen
  server seed, client seed pinned via `set_client_seed`, reels
  predicted through the real `draw_weighted` — one run per class
  (loss, two-match, each of the seven triples), printing reels,
  wallet rows, total, and coin balance.

Every class reconciles (`coins == total`) and the empirical set
matches the analytic set exactly. Before the fix the probe (which
reads the live tuple out of the test file) reported:
`missing from enumeration: [980, 20400]`, `in enumeration but
unreachable: [20380]`. After the fix: `missing: []`,
`unreachable: []` — the enumeration equals the true set.

### Reproduction of the flake

- **Stochastic, before the fix** (`repro_loop.py`: the test method
  run fresh — new engine + DB per iteration — 300 times in one
  process): **2 failures / 300 runs (0.67%)**, consistent with the
  1.7% 3x rate (expected ~5, sd ~2.2). Both failures are the total
  assertion.
- **Deterministic, before the fix** (`repro_deterministic.py`:
  fair table rigged to a 🍋 triple, then the test method itself
  run unmodified): fails with the verbatim slice-185 output —
  `tests/test_slots_quickstart.py:140`:
  `AssertionError: 980 not found in (300, 500, 780, 1380, 2380,
  20380)`.
- **Not a neighbour-order effect:** the test passes alone, plain,
  at head and at base (slice 185 proved the base case; this slice's
  before-phase repeats the head case), and the deterministic rig
  fails it in total isolation — no predecessor is needed.

## What changed

| File | Change |
|---|---|
| `tests/test_slots_quickstart.py` | The one assertion: tuple `(300, 500, 780, 1380, 2380, 20380)` → `(300, 500, 780, 980, 1380, 2380, 20400)` (+7 comment lines deriving each total from `THEME_MULTS` and the 20-coin pot on diamonds). No production code, no other test, no other file. (+7 / −1) |

No new test was added: the bug is the old test's enumeration, not
production, so a rigged-outcome test asserting 980/20400 would
pass on pristine base as well as after — it could not satisfy the
"must FAIL on base" rule for new tests. The deterministic rigs
above serve as the regression proof instead, and the widened
enumeration is itself the guard: any future payout change that
moves a total out of the true set fails this test.

Scope kept: the clock ratchet pin, the layering file,
`test_dynamic_imports_are_frozen`, the census (no number moved —
see below), the slice-169 guard test, slices 170–185 fixes, and
every other test/file untouched. In particular the other slots
flakes and the wager flakes were not touched (see leftovers).

## Before / after

### The target test

| | before (pristine base) | after |
|---|---|---|
| alone, pytest (plain) | pass, exit 0 (`target_alone_before.xml`) | pass, exit 0 (`target_alone_after.xml`) |
| alone, pytest ×20 (plain) | — (not run before; the loop below is the before evidence) | **0 failures / 20 runs** (`target_x20_*.xml`) |
| alone, in-process loop ×300 | **2 failures / 300 (0.67%)** — the flake, both on the total assertion | **0 failures / 300 (0.00%)** (`logs/repro_after.log`) |
| deterministic 🍋-triple rig | **FAILS** — `AssertionError: 980 not found in (300, 500, 780, 1380, 2380, 20380)` at line 140 | **passes** (0 failures) |
| deterministic 💎-triple rig | — (would fail: 20400 not in tuple) | **passes** (0 failures) |
| probe enumeration check | missing `[980, 20400]`, unreachable `[20380]` | missing `[]`, unreachable `[]` |

### The file — `tests/test_slots_quickstart.py` (17 tests)

| | before | after |
|---|---|---|
| plain (no `NM_HOME`) | **17 / 0 / 0** (`file_plain_before.xml`) | **17 / 0 / 0** (`file_plain_after.xml`) |
| isolated (`NM_HOME` set) | **17 / 0 / 0** (`file_iso_before.xml`) | **17 / 0 / 0** (`file_iso_after.xml`) |

### Neighbours — standard 9-file set (249 tests)

`test_agency_adapters_proactive.py`, `test_agency_authority.py`,
`test_batchb_registry_identity.py`, `test_finance_standalone.py`,
`test_fix17_weaknesses.py`, `test_layering.py`,
`test_slots_quickstart.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before (pristine base) | after (worktree) |
|---|---|---|
| plain (no `NM_HOME`) | **248 / 0 / 1** (`neigh_plain_before.xml`) | **248 / 0 / 1** (`neigh_plain_after.xml`) |
| isolated (`NM_HOME` set) | **248 / 0 / 1** (`neigh_iso_before.xml`) | **248 / 0 / 1** (`neigh_iso_after.xml`) |
| skip (all four runs) | `test_9_boomplay_search_live` (live Boomplay search unavailable) | same test, same cause |

The failure set is identical apart from the absence of the flake:
no failure in any of the four neighbour runs, before or after —
the flake's 1.7% per-run rate means it shows in roughly one run
in sixty, so its absence here is expected and the loop + rigs
above are the real before/after evidence. Real-home churn on the
plain runs is the same four paths slice 185 recorded
(`failures/agency.json`, `failures/media-download-failures.json`,
`failures/tools.registry.json`, `planning/world_graph.db` — plain
runs only; isolated runs change 0 paths); the planning journal
stays ABSENT throughout (tree 8,157 files before and after every
run).

### Ruff on the touched file

Base counts via `git show c2b41686:<path>` piped to ruff with
`--stdin-filename`, vs the worktree file after the edit.

| File | base | after |
|---|---|---|
| `tests/test_slots_quickstart.py` | 1 (I001 import block unsorted) | 1 — identical |

The finding is pre-existing and untouched, out of scope.

### Census — no number moved

The edit adds 7 comment lines and changes one code line in place;
the census counts non-blank, non-comment lines, so the regen
(`regen_census.py`, slice-142 one-step, `logs/regen.txt`) prints
exactly slice 185's numbers: test functions **53,265**, test files
2,556, total files 5,863, total lines **2,261,881**, `nomorals/`
lines 1,471,867. No README / `docs/SUITE_RUNTIME.md` change was
needed (the measured date/branch there — 2026-12-19
`feat/games-classes-improve-slice185` — is still the measurement
these numbers come from). `tests/test_stale_numbers.py` passes
**7/7** after (run together with the slice-169 guard test,
`tests/test_lazy_constants_guard.py` 4/4 — 11/11 in
`stale_guard_after.xml`).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`,
run from inside the worktree with `PYTHONPATH` pointed at the
worktree and `TMPDIR=~/workspace/cap-sweep-scratch/s186/tmp`.

- Single attempt (`logs/doctor.log`, `logs/doctor.time`): exit code
  **0**, captured directly, 11:41:20 → 11:45:22 UTC (242 s). No retry needed.
- Output: health report, no tracebacks.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–185. The ✗ items are all "not provisioned/installed
  on this machine yet — provisions on demand" items, not failures.

- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s186/logs/doctor.log`.

## Leftovers

- **The group quickstart test has the same hole.**
  `test_group_quickstart_moves_estate_money_exactly` asserts the
  estate settle credit in `(0, 200, 400, 1000, 2000, 20000)` —
  the 3x credit (600) is missing from its enumeration too (same
  `THEME_MULTS`, same slice-107 origin). It will flake the same
  way at ~1.7% per run; the group test is out of this slice's
  scope by instruction (each flake needs its own investigation),
  so it is left for a future slice — which should also check
  whether its estate credit on a diamonds triple differs from
  the DM total (the jackpot pot lands in the personal wallet,
  not the estate, so the group credit for 💎³ should stay
  20000 — to be proven, not assumed).
- **`test_open_table_rebets_and_spins` and
  `test_group_open_table_forced_win_pays_the_estate`** (the other
  named slots flakes) were not touched either; both force their
  reels via `force_reels`, so their flakiness — if it recurs —
  has a different mechanism from this one and needs its own
  investigation, as instructed.
- **The wager flakes** (`test_nonwager_loss_settle_is_byte_identical`,
  `test_poker_buyin_and_quit_cashout`,
  `test_roulette_bet_escrows_and_quit_refunds`) — untouched, each
  needs its own investigation.
- **The plain neighbour run still rewrites four real-home paths**
  (agency / media-download / tools.registry failure journals and
  `planning/world_graph.db`) — correct plain-run behaviour (no
  `NM_HOME` means the real home *is* the default), carried from
  slices 181–185.
- **Observation, not a failure:** the after 300-run loop's log
  shows two `StorageError: transaction was rolled back by the
  stale-transaction watchdog` lines with a logged `game finish
  failed: slots` traceback (`engine.py:2787`, `_finish_inner`
  → `settlement.mark_applied`) — the engine's designed
  settle-abort path: `_finish` catches it, restores the room to
  active, and retries (up to 3 attempts); all 300 runs passed.
  It is a transient SQLite watchdog rollback under rapid
  in-process iteration, recovered by the retry; recorded here so
  a future reader of the log is not surprised.
- `test_commitments_household_honest_when_unmerged` and
  `tests/test_gapfix_camel.py` (3 chart/job tests) fail at base
  in this cell — pre-existing, unrelated, untouched (carried in
  slices 169–185's leftovers too).
- The old `~/.devon/` legacy-home sites remain (slices 165/166/
  179/180/181 scope notes) — untouched.
