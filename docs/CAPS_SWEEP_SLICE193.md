# Caps sweep — slice 193: the roulette night-mode settle-abort money gap — a reaped night settle that loses the winner's payout on retry

## What this slice did

The last wager-guard gap, open since slices 189–190, settled
with evidence and fixed at the cause. When the
stale-transaction watchdog reaps a roulette night settle
mid-finish, the engine's retry **loses the winning bettor's
payout**. The diagnosis is **class (b): a production bug** —
the settle-abort retry path drops a real credit, and the
test's exact assertions are correct. The deterministic probes
below force the watchdog to reap the night settle and drive
the table through the engine unmodified: before the fix every
abort rig ends at Ada **1070** instead of 1090 — the 20-coin
payout row is absent from the wallet — while the card still
prints the right reason (`"Ada: +10 🪙 (roulette night paid 20
on 10 staked)"`), slice 189's reason preservation working
exactly as designed. The fix is production-side, in the
engine's guard snapshot/unwind: `_snapshot_wager_guard` /
`_unwind_aborted_wager_settle` now cover the night shape
(`night_settled` / `night_payout` / `night_why`) the slice-188
way — snapshot before the first attempt, restore on abort in
both abort paths, only for transactional purses, with fresh
copies on both snapshot and unwind (slice 191's aliasing
rule, extended to the list shape). Unlike slices 186–192, a
committed test IS added here: production was wrong, so the
new test (`test_roulette_night_settle_reap_repays_the_winner`)
is the regression proof — it fails on pristine base with
`AssertionError: 1070 != 1090` and passes with the fix.
Classification: **production defect in the settle-retry
path, fixed at the cause** — the bets, the forced spin, the
payout math and the reason are all correct; the retry's guard
handling was wrong.

Worktree `~/workspace/nomorals-2.0-gc-s193`, base `11e8a6ac`
(slice 192 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and
pytest run — see the editable-install trap note in slice 181).
`TMPDIR=~/workspace/cap-sweep-scratch/s193/tmp`. All probes,
loops, scripts and logs live under
`~/workspace/cap-sweep-scratch/s193/`
(`repro_night.py` (clean / reap / reap-direct / patha /
double modes), `loop_night.py`, `s190_repro_*.py` /
`repro_poker_*.py` (the slices 188–192 regression rigs
re-pointed at this worktree), `split_settle.py` (slice 192's
byte-identity probe, re-pointed), `pristine/` (a `git archive`
of the base commit, for the before-loop and the new test's
fail-on-base proof), `after_neigh.sh`, `runs/`, `logs/`).

## Diagnosis — the retry remembers the reason and drops the money

### The gap, as observed

There is no existing engine-level night test with exact
money assertions. The closest anchor,
`test_roulette_night_settle_is_idempotent`
(`tests/test_games_slice15.py:685-696`), drives
`wager_settle` directly on a table whose moves never place
a bet (`"red 10"` / `"black 10"` are not `bet …` moves, so
no escrow exists, the spin never happens, and the settle is
a zero-escrow refund) — it pins only that a second settle
does not credit again. The night money path was therefore
unexercised under abort, and the gap hid behind two facts:
the losing bettor's credit is 0 (nothing to lose — Bob is
always exactly right), and the retry prints the right
reason (slice 189), so only an exact-winner-balance
assertion can see the loss.

### The night settle path (production code, fixed here)

`RouletteGame` night mode (`casino.py:567, 779, 833-904`):
the spin computes the per-player net into
`state["night_payout"]` (before any settle runs) and the
escrow lives in `state["night_escrow"]`. `wager_settle`
then, per player: credits `escrow + net` from the bound
purse, marks the player in `state["night_settled"]` (a
sorted list) and records `state["night_why"][player.key]`
(a per-player dict, mutated in place via `setdefault`).
A second call for the same player early-returns
`(night_payout[key], night_why[key])` without crediting —
the guard that makes the settle idempotent, and the trap
when the first credit rolls back.

`GameEngine._finish` retries `_finish_inner` up to 3
times on a settle abort. Slice 188's snapshot
(`_snapshot_wager_guard`) covered only `wager_settled` /
`wager_net` / `wager_why` — the night keys were never in
its list, so neither abort path unwound them:

- **(b) at `mark_applied` / commit:** the watchdog reaps
  the settle transaction; `_finish`'s except handler
  unwinds the casino guard (a no-op here — the night
  table never sets `wager_settled`) and retries. The
  retry's `wager_settle` sees Ada in `night_settled` and
  early-returns the net and reason without crediting.
- **(a) inside the transaction try block:** the
  `settle_aborted` branch unwinds before `self._persist(room)`
  — again only the casino keys — so the persisted guard
  still claims Ada settled, and the recovery sweep would
  short-circuit the same way.

The two durabilities from slice 188 still govern the fix:
the DM games wallet (`StorePurseBackend`) rides the
sqlite transaction, so a rollback takes the credit back
and the retry MUST re-pay; the group estate journals to
JSON outside it, so its guard must stay put. The unwind's
existing `credits_join_settle_transaction` gate already
makes that distinction, so the night keys ride the same
gate — no new purse logic was needed.

One shape check against the actual code, where the brief's
expectation needed adjusting: `night_payout` is NOT a
guard mutation — the settle only reads it (it is written
once, at spin time, before `_finish` snapshots). The
guard mutations are `night_settled` (reassigned as a
sorted list, not mutated in place) and `night_why`
(mutated in place). The fix snapshots `night_payout`
anyway and restores it verbatim: the unwind pops it, so
leaving it out of the restore would delete the payout
figures from a persisted aborted state and the retry
would pay escrow-only. The copy discipline is extended
to the list shape (`list(val)` on snapshot and on
unwind) even though the night settle reassigns rather
than mutates the list — that is what keeps the snapshot
true across a second abort, the slice-191 rule applied
to the third shape.

Classes (a)/(c)/(d) are excluded the slice-186 way: the
expected numbers are the exact arithmetic of the escrow,
the paytable and the purse (proven by the baseline probe:
Ada 1090 = 1000 − 10 + 20 payout + 80 First Blood quest,
Bob 990, xp 30/12, points 100/10, single payout row);
every rig reproduces in total isolation with no
predecessor (fresh engine + DB per run); the forced spin
is deterministic (`Random(2).randint(0, 36) == 3`, red —
Ada on red wins 2x, Bob on black loses), so there is no
unseeded outcome being asserted.

### The deterministic repros

`repro_night.py` drives a two-player night table through
the engine (Ada 1000 / Bob 1000, `bet red` / `bet black`,
forced red spin, `spin` → `_finish`) in five modes. The
clean mode is the baseline; the other four are the proof.

Before the fix, every abort rig fails identically:

```
write agents: rolling back transaction held by thread MainThread
  for 5.9s — idle for 5.8s with no statement in flight (writer idle)
game finish failed: roulette
PROBE-N: mark_applied calls=2 record_outcome calls=0
PROBE-N: Ada coins=1070 (exp 1090) xp=30 points=100
PROBE-N: Bob coins=990 (exp 990) xp=12 points=10
PROBE-N: Ada wallet = [(80, 'quest:roulette-generic-wins-1'),
  (-10, 'game:roulette roulette night bet'), (1000, 'seed funding')]
  # NO (20, 'game:roulette roulette payout') row — the credit is gone
PROBE-N: FAIL mode=reap
```

And the retry's card, from the same run, prints the money
it did not pay:

```
🏁 Ada wins.
Ada: +10 🪙 (roulette night paid 20 on 10 staked)
Bob: -10 🪙 (roulette night wager lost)
```

The reply line and the purse disagree in exactly the way
the mechanism predicts: the early return re-issues the net
and the stored reason (slice 189), while the purse never
received the 20.

### Stochastic reproduction

- **In-process loop ×300, before the fix**
  (`loop_night.py` against the pristine `git archive`,
  `logs/loop_before.log`): **6 failures / 300 (2.00%)** —
  iters 163, 166, 208, 231, 232, 288, every one Ada 1070
  / Bob 990. Unlike slices 188–192's 0/300 quiet loops,
  this loop caught the flake live: the watchdog fires
  spontaneously under loop load (each iteration builds a
  fresh engine, ~1s each, so the run is loaded enough to
  trip the 1.0s idle bound). The loop is both the honest
  stochastic record and a second, unforced reproduction.
- **In-process loop ×300, after the fix**
  (`logs/loop_after.log`): **0 failures / 300 (0.00%)**.

## What changed

| File | Change |
|---|---|
| `nomorals/games/engine.py` | `_snapshot_wager_guard` now snapshots the night shape too — `night_settled`, `night_payout`, `night_why` alongside `wager_settled` / `wager_net` / `wager_why` — with the copy rule extended to lists (`list(val)`), so the snapshot can never alias room state. `_unwind_aborted_wager_settle` pops the three night keys and restores them from the snapshot with fresh copies (dict → `dict(val)`, list → `list(val)`), in both abort paths (it is the shared helper, called from `_finish`'s except handler and from `_finish_inner`'s `settle_aborted` branch before `_persist`). The transactional-purse gate is unchanged: a group-estate night settle keeps its guard, exactly as slice 188's slots group case does. (+44 / −8, incl. docstrings) |
| `tests/test_wager_integrity.py` | New test `test_roulette_night_settle_reap_repays_the_winner` (in `CasinoDmTests`, after the day-roulette refund test): two-player night table, forced red spin, `mark_applied` raises the watchdog `StorageError` once (the fast reap — no 7s sleep, so the test stays ~1s), then asserts `mark_applied` calls 2, both reason strings in the settle text, Ada **1090**, Bob **990**, exactly one `(20, 'game:roulette roulette payout')` row for Ada and no payout row for Bob. It **fails on pristine base** (`AssertionError: 1070 != 1090`, proven against the `git archive` copy) and passes with the fix. (+60, incl. the two imports, sorted — the first draft added one I001, fixed by moving the `settlement` import) |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,265 → **53,266** (+1, the new test), test files 2,556, total files 5,863 unchanged; total lines 2,262,116 → **2,262,195** (+79 counted), `nomorals/` lines 1,472,102 → **1,472,134** (+32); date/branch → 2026-12-19 `feat/games-classes-improve-slice193`. |

No production behaviour changed on the no-abort path: the
snapshot is taken the same way (three more keys, same
values), the unwind only runs after a settle abort, and a
direct `_finish_inner` caller has no snapshot, so the
helper is a no-op there. The guard's normal role is
untouched — a committed night settle still marks each
bettor, a second settle still short-circuits without
re-crediting (the anchor test proves it), and a pre-finish
guard (e.g. from a leave) is restored rather than popped.
No double-pay is possible from this change: the unwind
still only fires after a settle abort, and only for
purses whose credits join the rolled-back transaction;
every after-rig below shows a single payout row. The new
test is itself the guard: any future settle change that
loses a night credit on retry fails it.

Scope kept: the night abort/retry path only — no other
queue item, no other test touched.

## Before / after

### The target tests

| | before (pristine base) | after |
|---|---|---|
| new test, pytest alone | **FAILS** — `AssertionError: 1070 != 1090` at `tests/test_wager_integrity.py:299` (run against the pristine `git archive`, `runs/night_test_base.xml`) | **passes** (`runs/night_test_after.xml`) |
| new test + anchor, pytest ×20 (plain) | — (the new test did not exist; the anchor alone passed 20/20 in its own file runs — see below) | **20 / 20 pass, 0 failures** — both tests in every run (`runs/night_x20_after_*.xml`) |
| anchor alone, pytest (plain) | pass, exit 0 | pass, exit 0 |
| alone, in-process loop ×300 (clean night drive) | **6 failures / 300 (2.00%)** — iters 163, 166, 208, 231, 232, 288, all Ada 1070 (`logs/loop_before.log`, pristine) | **0 failures / 300 (0.00%)** (`logs/loop_after.log`) |
| deterministic watchdog-reap rig, night (path b, real 7s reap) | **FAILS** — Ada **1070**, no payout row, `mark_applied` calls 2 (`logs/night_reap_before.log`) | **passes** — Ada **1090**, Bob **990**, single payout row, `mark_applied` calls 2 (`logs/night_reap_after.log`) |
| deterministic fast-reap rig, night (direct `mark_applied` raise) | **FAILS** — Ada **1070**, no payout row (`logs/night_reapdirect_before.log`) | **passes** — Ada **1090**, single payout row (`logs/night_reap-direct_after.log`) |
| deterministic in-txn abort rig, night (path a, `record_outcome` raises once) | **FAILS** — Ada **1070**, no payout row, `record_outcome` calls 3 (`logs/night_patha_before.log`) | **passes** — Ada **1090**, `record_outcome` calls 3 (`logs/night_patha_after.log`) |
| deterministic double-abort rig, night (path a + reap) | **FAILS** — Ada **1070**, no payout row, `mark_applied` calls 2, `record_outcome` calls 5 (`logs/night_double_before.log`) | **passes** — Ada **1090**, single payout row (`logs/night_double_after.log`) |
| baseline profile (no abort) | Ada 1090, Bob 990, xp 30/12, points 100/10, single payout row (`logs/night_clean_before2.log`) | identical — Ada **1090**, Bob **990**, xp **30/12**, points **100/10**, single payout row (`logs/night_clean_after.log`) |

### Regression rigs — slices 188–192, re-run on the final code

All re-pointed at this worktree (`s190_repro_*.py`,
`repro_poker_*.py`); every one passes, so the widened
snapshot/unwind does not regress the single-abort, reason,
or double-abort paths (`logs/*_after.log`):

| Rig | After |
|---|---|
| slice-188 personal-wallet reap (slots) | **passes** — final coins **1080**, payout row present |
| slice-189 group reap (slots estate) | **passes** — estate **1200**, single `(400, 'game:slots slots payout')` entry |
| slice-189 reason-preservation rig (all shapes) | **ALL PASS** |
| slice-190 roulette reap (path b) | **passes** — `mark_applied` calls 2 (the `case.engine` AttributeError in its post-read is the rig's pre-existing quirk, identical in slice 190's own after-log) |
| slice-190 roulette path-a abort | **passes** — coins **100**, single refund row |
| slice-190 roulette C1 swallowed credit | **passes** — coins **100** |
| slice-190 roulette C2 deferred read | **passes** — coins **100** |
| slice-190 roulette C3 deferred write | **passes** — coins **100** |
| slice-190 roulette C6-coins split | **passes** — coins **100** |
| slice-190 roulette C6-xp split | **passes** — coins **100**, xp **12** |
| slice-191 poker reap (path b) | **passes** — coins **500**, single cash-out row |
| slice-191 poker path-a abort | **passes** — coins **500**, xp **18**, points **20** |
| slice-191 poker C1 / C2 / C3 | **passes** — coins **500** each |
| slice-191 poker C6-coins / C6-xp double-abort | **passes** — coins **500**, xp **18**, points **20** each |
| slice-192 numberguess byte-identical settle (split probe ×100) | **passes** — **1 distinct settle hash in 100 runs** (move echo still varies, 64 distinct, by design) (`logs/split_settle_after.log`) |

### The file — `tests/test_wager_integrity.py` (26 tests, was 25)

| | before | after |
|---|---|---|
| plain (no `NM_HOME`) | **25 / 0 / 0** (slice 192's after-run on this base — the valid baseline, since slice 192 changed only production code and census docs) | **26 / 0 / 0** (`runs/file_plain_after.xml`) |
| isolated (`NM_HOME` set) | **25 / 0 / 0** (same baseline) | **26 / 0 / 0** (`runs/file_iso_after.xml`) |

### The anchor file — `tests/test_games_slice15.py` (76 tests; outside the neighbour set, added here)

| | before | after |
|---|---|---|
| plain (no `NM_HOME`) | — (not run before; the anchor test passed in the ×20 after-runs and the file is untouched) | **76 / 0 / 0** (`runs/slice15_plain_after.xml`) |
| isolated (`NM_HOME` set) | — (same) | **76 / 0 / 0** (`runs/slice15_iso_after.xml`) |

### Neighbours — standard 9-file set (250 tests, was 249 — the new test)

`test_agency_adapters_proactive.py`, `test_agency_authority.py`,
`test_batchb_registry_identity.py`, `test_finance_standalone.py`,
`test_fix17_weaknesses.py`, `test_layering.py`,
`test_slots_quickstart.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before (slice 192 after-runs on this base) | after (worktree) |
|---|---|---|
| plain (no `NM_HOME`) | **248 / 0 / 1** ×3 (249 tests) | **249 / 0 / 1** ×3 (`runs/neigh_plain_after_1/2/3.xml`) |
| isolated (`NM_HOME` set) | **248 / 0 / 1** ×3 (249 tests) | **249 / 0 / 1** ×3 (`runs/neigh_iso_after_1/2/3.xml`) |
| skip (all runs) | `test_9_boomplay_search_live` (live Boomplay search unavailable) | `test_9_boomplay_search_live` (same skip in every run) |

The plain after runs rewrote the same four real-home paths
(their mtimes advanced to the run: `failures/agency.json`,
`failures/media-download-failures.json`,
`failures/tools.registry.json`, `planning/world_graph.db` —
plain runs only; isolated runs change 0 paths); the planning
journal stays ABSENT.

### Ruff on the touched files

Base counts via `git show 11e8a6ac:<path>` piped to ruff with
`--stdin-filename`, vs the worktree files after the edit.

| File | base | after |
|---|---|---|
| `nomorals/games/engine.py` | 22 | 22 — identical finding set (same codes, messages) |
| `tests/test_wager_integrity.py` | 0 | 0 — identical. The first draft added one I001 for the `settlement` import placement; the import was moved (before `games.engine`), back to 0. |

All findings are pre-existing and untouched.

### Census — counts moved, docs updated

The edit adds counted code lines and one test function, so
the regen (`regen_census.py`, slice-142 one-step,
`logs/regen.txt`) moves the totals: test functions **53,265
→ 53,266** (+1), test files 2,556, total files 5,863,
total lines **2,262,116 → 2,262,195** (+79),
`nomorals/` lines **1,472,102 → 1,472,134** (+32).
README updated in its 3 spots and `docs/SUITE_RUNTIME.md`
in its measured-shape block, date/branch → 2026-12-19
`feat/games-classes-improve-slice193`, in the same commit; no
.py file was added or removed between the regen and the
commit. `tests/test_stale_numbers.py` passes **7/7** after
(run together with the slice-169 guard test,
`tests/test_lazy_constants_guard.py` 4/4 — 11/11 in
`runs/stale_guard_after.xml`).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s193/nmhome-doctor`), run from
inside the worktree with `PYTHONPATH` pointed at the worktree
and `TMPDIR=~/workspace/cap-sweep-scratch/s193/tmp` — one
attempt, **exit 0**, 18:08:14 → 18:12:31 UTC (**257s**),
**14 ✓ / 8 ✗** (`logs/doctor.log`, `logs/doctor.time`). No
tracebacks. The 8 ✗ are the usual informational notes (no LLM
provider → scripted mock; native libs libvecsim/libmlptrain/
libbpe/libmemextract not built → pure-Python fallbacks;
frida/gdb not provisioned on this machine). Doctor is a health
report, NOT a boot — never claim "Devon: ready" from it.

## Leftovers

- **The anchor night test is nearly vacuous** (see
  Diagnosis): its `"red 10"` / `"black 10"` moves never
  place a bet, so it settles a zero-escrow refund and pins
  only idempotence, not money. The new committed test is
  the money pin; the anchor was left untouched per the
  slice-186 rule (its expectations are correct as far as
  they go, and the new test supersedes it for money). A
  future slice could drive real bets through the anchor,
  but that would duplicate the new test.
- **A group-estate night settle was not rigged.** The
  unwind gate (`credits_join_settle_transaction`) is the
  same one slice 188 proved for group slots, and the
  night keys ride it unchanged — a group night settle
  aborted mid-flight keeps its guard and does not
  double-pay, by the same argument. A group-night rig
  would be the direct proof; it belongs to a slice that
  owns group-night coverage.
- **The plain neighbour run still rewrites four real-home paths**
  (agency / media-download / tools.registry failure journals and
  `planning/world_graph.db`) — correct plain-run behaviour (no
  `NM_HOME` means the real home *is* the default), carried from
  slices 181–192.
- `test_commitments_household_honest_when_unmerged` and
  `tests/test_gapfix_camel.py` (3 chart/job tests) fail at base
  in this cell — pre-existing, unrelated, untouched (carried in
  slices 169–192's leftovers too).
- The old `~/.devon/` legacy-home sites remain (slices 165/166/
  179/180/181 scope notes) — untouched.
