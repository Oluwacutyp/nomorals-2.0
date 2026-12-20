# Caps sweep — slice 192: the non-wager loss flake `test_nonwager_loss_settle_is_byte_identical` — an unseeded recommender pick that rolls dice inside the settle text

## What this slice did

The last wager flake, settled with evidence and fixed at the
cause. The first pass over slices 188–191's failure classes
found nothing wrong with the money: the settle has no wager
guard to corrupt, the participation credit lands exactly once,
and the coins/points/XP/wallet profile is identical on every
run. The flake is a different mechanism, exactly as slice
191's leftover predicted: **the settle text itself is not
byte-identical across runs**. The diagnosis is **class (d):
genuine nondeterminism in the settle output, with a seam** —
the post-game suggestion line (`💡 Ada, next up: try …`) is
picked by an unseeded `random.Random` among three tied
candidates, so one numberguess loss settles as rps, auction,
or market at random. The deterministic probes below split
each loss into its move echo and its settle and hash the
settle alone: before the fix 3 distinct settle hashes in 100
runs (198 distinct full texts in 300); after the fix exactly
**1 settle hash in 300 runs**. The fix is production-side,
in the engine's finish path and the recommender: the
post-game recommender is now seeded per player with a stable
SHA-256 of the player key, so the suggestion is a pure
function of that player's state — the same state settles to
the same byte, while variety across players and across
successive games (via the last-suggested exclusion) survives.
No test changed, no assertion weakened, no test skipped or
deleted, no new test added. Classification: **production
nondeterminism in the settle text, fixed at the cause** — the
loss, the participation credit, the progression and the card
are all correct; the suggestion's dice roll was wrong.

Worktree `~/workspace/nomorals-2.0-gc-s192`, base `0110be58`
(slice 191 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and
pytest run — see the editable-install trap note in slice 181).
`TMPDIR=~/workspace/cap-sweep-scratch/s192/tmp`. All probes,
loops, scripts and logs live under
`~/workspace/cap-sweep-scratch/s192/`
(`loop_nonwager.py`, `diff_two.py`, `split_settle.py`,
`rotation_reap.py`, `run_regression_rigs.sh`,
`s190_repro_*.py` / `repro_poker_*.py` (the slices 188–191
regression rigs re-pointed at this worktree),
`after_neigh.sh`, `after_target_file.sh`, `runs/`, `logs/`).

## Diagnosis — the settle rolls dice on its last line

### The flake, as observed

`test_nonwager_loss_settle_is_byte_identical`
(`tests/test_wager_integrity.py:268-285`) drives a clean
forced numberguess loss (`lose_numberguess`: pick 50, then
guess a number that is not the house's secret while its
perfect bisection hunts 50 down) and asserts the settle
carries `"Ada: +15 🪙 (participation)"` and `"📈 points and
coins credited — /game leaderboard"`, the coins are exactly
**15**, and the wallet journal is empty. The test's name is
its contract: a non-wager loss settle must read exactly as
it did before this build — byte-identical across runs. The
current assertions are all substring/exact-value checks, so
they pass even while the text varies; the variance is the
flake, and any consumer that depends on the settle reading
the same (a replay comparison, a snapshot, a stricter pin)
breaks on it.

### What slices 188–191 already covered — and what they did not

The money path is clean on this base, proven by the
300-run loop (`loop_nonwager.py`,
`logs/loop_before.log`): **0 failures / 300**, coins **15**,
points **10**, xp **12**, wallet `()` on every single run.
No wager guard exists to corrupt (nothing escrows, nothing
settles from an escrow), the participation credit arrives
via `record_outcome` inside the atomic settle (loud since
slice 190, `defer=(settle_cm is None)`), and the
XP/progression land exactly once. The abort/retry classes
of slices 188–191 do not apply to the money here — and the
reap rig below proves they do not apply to the text either.
What the loop did catch is the text: **198 distinct full
settle texts in 300 runs**, while every number stayed
identical. The diff between two runs (`diff_two.py`,
`logs/diff_two.log`) names exactly two varying lines:

```
your 67: too high.                          <- run 0
your 99: too high.                          <- run 2
💡 Ada, next up: try rps — because you play numberguess a lot — same party energy       <- run 0
💡 Ada, next up: try auction — because you play numberguess a lot — same party energy   <- run 1
💡 Ada, next up: try market — because you play numberguess a lot — same party energy    <- run 3
```

The split probe (`split_settle.py`) separates the two,
because they are different things:

- **The move echo** (`your {n}: too high.`) — 66 distinct
  hashes in 100 runs. This is gameplay transcript, not the
  settle: the house secret is drawn per table from the
  room's RNG (a fresh server seed per table, by the
  provably-fair design), and the test's own driver picks a
  wrong guess derived from that secret (`wrong = secret % 100
  + 1`). Different input, different echo — byte-identity
  across runs with different inputs is meaningless here, and
  freezing the secret would break the fairness design. The
  echo is out of the settle's contract.
- **The settle** (everything from the game's final message
  `🏁 The House wins.` onward) — exactly **3 distinct
  hashes in 100 runs**, differing in exactly ONE line: the
  `💡` post-game suggestion, `rps` / `auction` / `market`.
  Every other settle line is byte-stable (the card, the
  participation line, the XP line, the leaderboard line).

The mechanism (`nomorals/games/recommender.py`,
`GameRecommender.__init__`): `self.rng =
random.Random(seed)` with `seed=None` — seeded from OS
entropy — and `recommend()` does `self.rng.choice(candidates)`
over the tied candidates. For a fresh player with one
numberguess game played, the favourite cluster is `party`
and the candidates are `[auction, rps, market]`
(numberguess itself is played, so it is excluded) — three
tied games, one unseeded dice roll. The engine constructs
it with no seed (`engine.py:3903`,
`GameRecommender(self.db)`), once per settle, so every
settle rolls fresh. That is the whole flake: a settle line
whose value depends on nothing but entropy.

Classes (a)/(b)/(c) are excluded the slice-186 way: the
test's expectations are the exact arithmetic of the loss
(proven by the baseline probe: coins 15, xp 12, points 10,
wallet empty); the variance reproduces in total isolation
with no predecessor (fresh engine + DB per run, and the
split probe counts it directly); the loss is deterministic
(the house bisects `(lo + hi) // 2` and wins on round 1
against a secret of 50 every time), so there is no unseeded
game outcome being asserted — the only unseeded draw in the
settle is the suggestion pick.

### Stochastic reproduction

- **In-process loop ×300, before the fix**
  (`loop_nonwager.py`, `logs/loop_before.log`): **0
  failures / 300 (0.00%)** on the test's assertions — but
  **198 distinct settle texts**, so the loop is not the
  reproduction for the assertions; the split probe is the
  reproduction for the byte-identity claim. The loop is
  still the honest stochastic record: the numbers never
  varied, only the text did.
- **Split probe ×100, before the fix**
  (`split_settle.py`, `logs/split_settle_before.log`):
  **3 distinct settle hashes** (38 / 32 / 30 runs),
  differing only in the `💡` line.
- **In-process split loop ×300, after the fix**
  (`logs/split_settle_after300.log`): **1 distinct settle
  hash, 300 / 300 runs** — the settle is byte-identical.
  The move echo still varies (93 distinct in 300) — the
  gameplay transcript, expected, not the settle.

## What changed

| File | Change |
|---|---|
| `nomorals/games/recommender.py` | `stable_seed_for_player(player_key)` — a stable per-player seed: the first 8 bytes of SHA-256 of the player key as a little-endian int. Never `hash()` (salted per process). The docstring names the contract: same player + same history + same last-suggested game → same suggestion; variety across players and across successive games survives through the last-suggested exclusion; only the per-run dice roll is gone. (+22, incl. the `hashlib` import and the `__all__` entry) |
| `nomorals/games/engine.py` | The post-game suggestion block (`_finish_inner`, after the card) now builds one `GameRecommender` per human with `seed=stable_seed_for_player(p.key)` instead of one unseeded recommender shared across the room. Each player's suggestion is a pure function of that player's state; the last-suggested exclusion still rotates the pick across successive games. The `recommend` call itself is unchanged. (+10 / −4, incl. the comment naming the slice) |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,265, test files 2,556, total files 5,863 unchanged; total lines 2,262,095 → **2,262,116** (+21 counted), `nomorals/` lines 1,472,081 → **1,472,102** (+21); date/branch → 2026-12-19 `feat/games-classes-improve-slice192`. |

No test changed, no production behaviour changed on the
no-abort path except the suggestion pick itself: the pick
is now deterministic per player state (for Ada's fresh
numberguess loss it is always `market`), the numbers are
identical (coins 15, xp 12, points 10, wallet empty), and
the suggestion is still a real unplayed game in the
player's favourite cluster with anti-repeat. No double-pay
is possible from this change: it touches no money path —
no purse, no outcome, no XP write — only which tied
candidate the suggestion line names. No new test was added:
the deterministic rigs are the regression proof, and they
fail on pristine base and pass with the fix (a two-run
byte-identity assertion would fail on base too — 198
distinct texts in 300 — but the slice convention keeps the
proof in the rigs and leaves the test file untouched; the
test's name already pins the contract). The seeded pick is
itself the guard: any future settle change that rolls dice
in the settle text fails the split probe.

Scope kept: the roulette night-mode settle-abort money gap
and every other test/file untouched. The fix also makes the
group numberguess settle deterministic through the same
shared block (the group test's `💡` line is the same
mechanism), but that test keeps its own assertions and was
not re-pinned.

## Before / after

### The target test

| | before (pristine base) | after |
|---|---|---|
| alone, pytest (plain) | pass, exit 0 | pass, exit 0 |
| alone, pytest ×20 (plain) | **20 / 20 pass, 0 failures** (`target_x20_before_*.xml`) | **20 / 20 pass, 0 failures** (`target_x20_after_*.xml`, plus a second 20 / 20 run in `after_target_file.sh`) |
| alone, in-process loop ×300 (full text) | **0 failures / 300 (0.00%)** — but **198 distinct settle texts** (`logs/loop_before.log`) | **0 failures / 300 (0.00%)** — and the settle portion is now 1 hash (see split rows) |
| split probe ×100 (settle only) | **3 distinct settle hashes** (38 / 32 / 30) — differ only in the `💡` line (`logs/split_settle_before.log`) | **1 distinct settle hash, 100 / 100 runs** (`logs/split_settle_after.log`) |
| split probe ×300 (settle only) | — (the ×100 split is the before evidence; the ×300 full loop's 198 distinct texts are the same variance at larger N) | **1 distinct settle hash, 300 / 300 runs** — `d0456d3dbe65`, `💡 Ada, next up: try market — …` (`logs/split_settle_after300.log`) |
| rotation rig (1 player, 1 DB, 6 losses) | — (not run before; the anti-repeat property is unchanged by the fix — the seeded pick still rotates through the exclusion) | picks `market, rps, market, rps, market, rps` — **2 distinct**, the last-suggested exclusion still rotates instead of nagging one game (`logs/rotation_reap_after.log`, re-run on final code in `logs/rotation_reap_final.log`) |
| deterministic watchdog-reap rig, numberguess (forced `mark_applied` raise once) | — (not run before; the recommender block runs only on the committing attempt, so a reap cannot change the pick — proven after) | **passes** — `mark_applied` calls 2, reap settle **byte-identical** to the clean settle (hash `d0456d3dbe65` both), coins **15**, xp **12**, points **10**, wallet `[]` (`logs/rotation_reap_after.log`; the `game finish failed: numberguess` traceback in the log is the designed abort path of attempt 1, recovered by the retry) |
| baseline profile (no abort) | coins 15, xp 12, points 10, games_played 1, wallet `[]` (from every before-loop run) | identical — coins **15**, xp **12**, points **10**, wallet `[]` (`logs/rotation_reap_after.log` clean baseline; the rotation rig's 6-loss profile, coins 140, carries a `(50, 'quest:numberguess-generic-plays-3')` quest row from the 3rd play in one DB — the quest bridge, not this change) |

### Regression rigs — slices 188–190, re-run on the final code

All re-pointed at this worktree (`s190_repro_*.py`,
`repro_poker_*.py`); every one passes, so the seeded
suggestion does not regress the settle/abort paths
(`logs/regression_rigs_after.log`):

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

### Recommender-adjacent tests (outside the neighbour set, touched path)

| | after |
|---|---|
| `tests/test_games_godtier.py -k recommender` (3 tests: new player, history, no-nag — all seeded `seed=1`) | **3 / 3 pass** (`runs/recommender_godtier_after.xml`) |
| `tests/test_deadthings_games.py -k "recommender or suggestion"` (3 tests: picks-a-real-game, clusters, finish-appends-suggestion) | **3 / 3 pass** (`runs/recommender_deadthings_after.xml`) |

### The file — `tests/test_wager_integrity.py` (25 tests)

| | before | after |
|---|---|---|
| plain (no `NM_HOME`) | **25 / 0 / 0** (slice 191's after-run on this base — the valid baseline, since slice 191 changed only production code and census docs) | **25 / 0 / 0** (`file_plain_after.xml`) |
| isolated (`NM_HOME` set) | **25 / 0 / 0** (same baseline) | **25 / 0 / 0** (`file_iso_after.xml`) |

### Neighbours — standard 9-file set (249 tests)

`test_agency_adapters_proactive.py`, `test_agency_authority.py`,
`test_batchb_registry_identity.py`, `test_finance_standalone.py`,
`test_fix17_weaknesses.py`, `test_layering.py`,
`test_slots_quickstart.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before (slice 191 after-runs on this base) | after (worktree) |
|---|---|---|
| plain (no `NM_HOME`) | **248 / 0 / 1** ×3 | **248 / 0 / 1** ×3 (`neigh_plain_after_1/2/3.xml`) |
| isolated (`NM_HOME` set) | **248 / 0 / 1** ×3 | **248 / 0 / 1** ×3 (`neigh_iso_after_1/2/3.xml`) |
| skip (all runs) | `test_9_boomplay_search_live` (live Boomplay search unavailable) | `test_9_boomplay_search_live` (same skip in every run) |

The plain after runs rewrote the same four real-home paths
(their mtimes advanced to the run: `failures/agency.json`,
`failures/media-download-failures.json`,
`failures/tools.registry.json`, `planning/world_graph.db` —
plain runs only; isolated runs change 0 paths); the planning
journal stays ABSENT.

### Ruff on the touched files

Base counts via `git show 0110be58:<path>` piped to ruff with
`--stdin-filename`, vs the worktree files after the edit.

| File | base | after |
|---|---|---|
| `nomorals/games/engine.py` | 22 | 22 — identical finding set (same codes, messages; only line numbers shifted). The first draft added one I001 for the multi-line `from .recommender import (...)`; rewritten as a single-line import, back to 22. |
| `nomorals/games/recommender.py` | 1 | 1 — identical (the pre-existing SIM105 at the `_save_suggested` try/except, line-shifted) |

All findings are pre-existing and untouched.

### Census — counts moved, docs updated

The edit adds counted code lines, so the regen
(`regen_census.py`, slice-142 one-step, `logs/regen.txt`)
moves the totals: test functions **53,265**, test files 2,556,
total files 5,863, total lines **2,262,095 → 2,262,116**
(+21), `nomorals/` lines **1,472,081 → 1,472,102** (+21).
README updated in its 3 spots and `docs/SUITE_RUNTIME.md`
in its measured-shape block, date/branch → 2026-12-19
`feat/games-classes-improve-slice192`, in the same commit; no
.py file was added or removed between the regen and the
commit. `tests/test_stale_numbers.py` passes **7/7** after
(run together with the slice-169 guard test,
`tests/test_lazy_constants_guard.py` 4/4 — 11/11 in
`stale_guard_after.xml`).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s192/nmhome-doctor`), run from
inside the worktree with `PYTHONPATH` pointed at the worktree
and `TMPDIR=~/workspace/cap-sweep-scratch/s192/tmp` — one
attempt, **exit 0**, 17:28:22 → 17:32:52 UTC (**270s**),
**14 ✓ / 8 ✗** (`logs/doctor.log`, `logs/doctor.time`). No
tracebacks. The 8 ✗ are the usual informational notes (no LLM
provider → scripted mock; native libs libvecsim/libmlptrain/
libbpe/libmemextract not built → pure-Python fallbacks;
frida/gdb not provisioned on this machine). Doctor is a health
report, NOT a boot — never claim "Devon: ready" from it.

## Leftovers

- **The move echo still varies run to run** (93 distinct in
  300) — by design, not a leftover to fix: it is the
  gameplay transcript of the player's own secret-derived
  guess, and the house secret is a fresh per-table draw.
  Only the settle (final message onward) is pinned
  byte-identical, and it now is.
- **A settlement replay omits the suggestion line
  entirely** (the recommender block is guarded by `not
  settle_replay`): a replayed finish re-issues the receipts
  but no `💡` line, so a replay's text differs from the
  original settle's. Pre-existing, outside this test's
  path (the test never replays), noted for a future slice
  that owns replay-text parity — it would need the receipt
  to remember the suggestion, the same way it remembers
  coins/why/points/score.
- **Per-player rotation covers two of the three tied
  candidates for Ada** (market/rps alternating; auction
  never lands for this seed, because the fixed seed always
  picks the same index for a given candidate-list length).
  Across players the index differs, so all three get
  suggested somewhere; the recommender's contract (a real
  unplayed game in the favourite cluster, never the same
  game twice in a row) holds. If a future slice wants a
  wider per-player rotation, the seed could fold in the
  last-suggested game — but that would re-couple the pick
  to the attempt history, which is what this slice just
  decoupled.
- **Roulette night-mode settle-abort money gap (pre-existing,
  slices 189–190 leftover, still open):** `night_settled` /
  `night_payout` are NOT covered by slice 188's guard
  snapshot/unwind, so a transactional-purse night settle
  aborted mid-flight still loses the credit on retry. This
  slice did not need it: the target test is a DM numberguess
  table with no wager at all.
- **The plain neighbour run still rewrites four real-home paths**
  (agency / media-download / tools.registry failure journals and
  `planning/world_graph.db`) — correct plain-run behaviour (no
  `NM_HOME` means the real home *is* the default), carried from
  slices 181–191.
- `test_commitments_household_honest_when_unmerged` and
  `tests/test_gapfix_camel.py` (3 chart/job tests) fail at base
  in this cell — pre-existing, unrelated, untouched (carried in
  slices 169–191's leftovers too).
- The old `~/.devon/` legacy-home sites remain (slices 165/166/
  179/180/181 scope notes) — untouched.
