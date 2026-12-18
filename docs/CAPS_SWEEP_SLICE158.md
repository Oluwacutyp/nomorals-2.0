# Caps sweep — slice 158: fix the welcome-quest cap-stamp dedupe bug

## What this slice did

Slice 126 found (but, as a pin-only slice, could not fix) a real
production bug in the economy claim tick: a cap-blocked welcome
quest re-nudges every pass instead of once per period. This slice
fixes it at the cause in `nomorals/community/economy_jobs.py`,
and adds one boundary test pinning the once-per-join-epoch
contract. The two failing tests in
`tests/test_economy_claim_tick.py` now pass, 7/7 in the file.

Two corrections to slice 126's record, found by re-probing at
this base rather than trusting the claim:

1. Slice 126 said both tests fail with the same shape
   (`second["nudged_groups"] == 1`, expected 0). Only the first
   does. `test_cap_blocked_quest_nudges_not_vanishes` fails
   EARLIER, at `summary["cap_blocked"] == 1` — it is 2, not 1.
   The second cap-blocked count is the locked welcome-chain step
   `welcome_be_helpful`, which the tick miscounts as cap-blocked
   (see "Diagnosis" below). The stamp bug alone cannot fix that
   test; the locked-quest miscount has to go too. Both defects
   live in the same loop of the same function, and both are the
   tick mishandling welcome-chain quests — one fix, one slice.
2. Slice 126's root-cause statement is right about the mechanism
   but imprecise about the location: `_period_key("welcome", ts)`
   is NOT buggy — its documented contract is that the caller
   passes the member's join timestamp, and
   `tests/test_social_growth.py::test_welcome_period_key_is_join_epoch`
   pins exactly that. The bug is the CALLER: the tick passed
   `now`, the pass time, where the organ's own seam
   (`GroupEconomy._quest_period_key`, the bucket `claim_quest`
   records claims under) passes the member's join epoch. The fix
   calls the seam; `_period_key` itself is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s158`, base `83cf837c`
(slice 157 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe).
`TMPDIR=~/workspace/cap-sweep-scratch/s158/tmp`.

## The bug

The tick's quest loop computed the dedupe period with the raw
period function and the pass time:

```python
period = _period_key(QUESTS[quest_id]["period"], now)
```

For daily/weekly quests that is a stable calendar bucket
(`2026-12-18`, `2026-W51`). For a welcome quest
`_period_key("welcome", ts)` returns `f"welcome:{int(ts)}"` —
it buckets by join epoch and expects the CALLER to pass the
member's join timestamp. Passed `now`, it embeds the raw
pass timestamp, so the cap stamp written on pass 1
(`cap:quest:7:welcome_be_helpful:welcome:1797508799`) never
matches the lookup key on pass 2
(`...:welcome:1797508859`), and the quest re-nudges every
pass. The daily/mining stamps dedupe correctly because their
keys are stable.

Period semantics, decided from the code, not a guess: the
welcome period is the member's join epoch — claimable once
ever, in chain order. That is stated in three places that agree
with each other: the `QUESTS` table comment ("`welcome` is the
join-epoch period … claimable once ever, in chain order"),
`_period_key`'s docstring ("the caller passes the member's join
timestamp (not `now`), so the key is stable for the member's
whole life in the group and the chain pays once ever"), and
`_quest_period_key`'s docstring ("calendar for daily/weekly,
the member's join epoch for welcome"). So the correct key for
the tick is the member-aware bucket — stable within the period
(the member's lifetime), and it cannot collide across quests
or groups because the stamp already carries `user_id`,
`quest_id`, and the bucket. There is no "next welcome period":
once ever IS the period. The alternative considered (a stable
daily bucket for welcome, e.g. `welcome:2026-12-18`) was
rejected: it would re-nudge a once-ever quest every day and
disagree with the bucket `claim_quest` records the claim
under. No second behaviour was built — the tests pin once per
period, and the fix implements exactly that.

## Diagnosis, with probe evidence

Probe: `~/workspace/cap-sweep-scratch/s158/probe.py`
(`probe_before.txt`), run at base:

- `_period_key("welcome", NOW)` → `welcome:1797595199`;
  `_period_key("welcome", NOW + 60)` → `welcome:1797595259` —
  **unstable within one period**. Daily (`2026-12-18`) and
  weekly (`2026-W51`) are stable at both times — the contrast
  is the evidence.
- The member-aware seam is stable:
  `econ._quest_period_key(G, "7", "welcome", NOW)` →
  `welcome:1797595199` at both `NOW` and `NOW + 60` (the join
  epoch, `1797595199.9999995`).
- In the slice-126 scenario (3 `helpful_answer` activities,
  earn cap 10): `quest_progress` reports TWO complete quests —
  `helpful_3` (daily, unlocked, claimable) and
  `welcome_be_helpful` (welcome, `locked=True`,
  `claimable=False`: the earlier chain steps `say_hello` /
  `join_in` / `play_along` are incomplete). Pass 1:
  `auto_claimed 0, cap_blocked 2, nudged_groups 1`, stamps
  `cap:quest:7:helpful_3:2026-12-18` and
  `cap:quest:7:welcome_be_helpful:welcome:1797595199`. Pass 2:
  `cap_blocked 2, nudged_groups 1`, 2 cards sent — the welcome
  stamp never matches. So the `cap_blocked == 2` in
  `test_cap_blocked_quest_nudges_not_vanishes` is the locked
  step being counted as cap-blocked: the tick's auto branch
  treats any `claim_quest(...) is None` as "the earn cap is
  the blocker", but `claim_quest` also returns `None` for a
  locked quest. A locked step is not claimable and not
  cap-blocked — and its nudge line ("complete but the earn cap
  blocks the payout … `/quests claim welcome_be_helpful`")
  points at a claim button that cannot pay.

Call-site map (whole-tree grep for `_period_key`, `cap:quest`,
`welcome:` key consumers):

| Call site | Period it can see | Verdict |
|---|---|---|
| `economy_jobs._tick_group:203` | any `QUESTS` period, incl. `welcome` | **THE BUG** — fixed here |
| `group_economy._earned_in_period:867` | daily/weekly only (cap names `earn_daily`/`earn_weekly`) | clean |
| `group_economy.quest_progress:1108` (`kind == "quest"` branch) | only `quest_master` has kind `quest` (weekly) — no welcome quest has kind `quest` | latent same shape, unreachable today; leftover, not touched |
| `group_economy.group_quest_progress:1796`, `group_quest_top_contributor:1835` | `GROUP_QUESTS` — all three weekly | clean |
| `group_surface.group_quest_cycle:5885`, `runtime_group.py:21694` (group-quest board) | `GROUP_QUESTS` — all weekly | clean |
| `group_exchange._period_key` (weekly), `token_economy._period_key` (daily/weekly/monthly), `math_economy._period_key` (daily/weekly) | no `welcome` branch at all | clean — separate functions, no bug |
| `group_economy.activity_count:1072`, `_quest_period_key:1086` | welcome handled by join epoch | the correct seam — reused, not duplicated |

Stamp readers/writers: `cap:quest:` / `nudge:quest:` stamps are
written and read only inside `_tick_group` (`_stamped` /
`_stamp`, both branches share the one `period` variable), so
the fix dedupes everywhere the stamp is consulted. No other
code parses or compares the `welcome:<ts>` key shape (grep for
`welcome:` across `nomorals/` and `tests/` finds only the
`_period_key` definition, its docstring, the group-surface
welcome text, and the `test_social_growth` pin — none of them
consume tick stamps). No migration exists for the stamps.

## What changed

| File | Change |
|---|---|
| `nomorals/community/economy_jobs.py` | The tick's quest loop now skips locked quests and computes the period with the member-aware bucket (`econ._quest_period_key(key, user_id, QUESTS[quest_id]["period"], now)`) instead of `_period_key(period, now)`; the now-unused `_period_key` import is dropped. |
| `tests/test_economy_claim_tick.py` | New `test_cap_blocked_welcome_quest_nudges_once_per_join_epoch` (boundary test). |
| `README.md`, `docs/SUITE_RUNTIME.md` | Census regen (see below). |
| `docs/CAPS_SWEEP_SLICE158.md` | This doc. |

The production diff, in full:

```python
# _tick_group — quest loop
-                if not quest.get("complete") \
-                        or quest.get("claimed"):
+                if not quest.get("complete") \
+                        or quest.get("claimed") \
+                        or quest.get("locked"):
+                    # A locked welcome-chain step is neither
+                    # claimable nor cap-blocked: the earlier steps
+                    # must complete first.  Counting it as
+                    # cap-blocked mislabels it and nudges a claim
+                    # button that cannot pay.
                     continue
-                period = _period_key(
-                    QUESTS[quest_id]["period"], now)
+                # The member-aware bucket: calendar for
+                # daily/weekly, the member's join epoch for
+                # welcome — the same bucket claim_quest records
+                # the claim under.  _period_key("welcome", now)
+                # embeds the raw timestamp, so a cap stamp written
+                # on one pass never matched the next pass's key
+                # and the quest re-nudged every pass.
+                period = econ._quest_period_key(
+                    key, user_id, QUESTS[quest_id]["period"], now)
```

Key format before/after, for a welcome quest of member `7` in
group `G` with join epoch `1797595199`:

- before: `cap:quest:7:welcome_be_helpful:welcome:1797595199`
  on pass 1, `...:welcome:1797595259` on pass 2 — a different
  key every pass.
- after: `cap:quest:7:welcome_be_helpful:welcome:1797595199`
  on every pass — the join epoch, stable for the member's life
  in the group. Daily/weekly stamp keys are unchanged
  (`...:helpful_3:2026-12-18`, `...:2026-W51`).

Old-stamp handling: stamps written by the old code
(`welcome:<raw pass ts>`) simply never match the new lookup
key, so a member with an old stale stamp gets **one more**
nudge on the first pass after the fix, and then the new stable
stamp is written and dedupes forever after. That is the only
cost, it is self-healing, and the 40-day stamp prune clears
the dead keys. No migration was built: the old stamps carry
no information worth preserving (they name a pass time, not
a period), and matching both shapes would keep the buggy key
alive as a second dedupe path.

### The new test

`test_cap_blocked_welcome_quest_nudges_once_per_join_epoch`
unlocks the welcome chain up to `be_helpful` (10 messages, 1
game play, 1 helpful answer), claims the three earlier steps
— which also completes `quest_master` (three quest claims in
a week), so that is claimed too, leaving exactly one
cap-blocked quest — sets the earn cap below the reward, and
asserts: pass 1 `cap_blocked == 1` with exactly one card
carrying the cap line; the written stamp is exactly
`cap:quest:7:welcome_be_helpful:welcome:<join epoch>`; pass 2
sends no second card; a pass 30 days later still sends none
(welcome is once ever); lifting the cap lets the quest
auto-claim.

- **Fail-on-base verified**: run in a pristine base worktree
  at `83cf837c` (`~/workspace/cap-sweep-scratch/s158/base-wt`,
  `git archive` extraction, modified test file copied in) —
  it FAILS there at the pass-2 assertion
  (`len(send.sent) == 2`, expected 1), the right reason.
- **One first-draft correction, not a code issue**: the draft
  asserted `cap_blocked == 1` but got 2 — the second count was
  `quest_master`, completed by the three setup claims; the
  test now claims it in setup with a comment. That interaction
  is real system behaviour (three quest claims in a week
  complete Quest Master), not a defect.

## Before / after

### `tests/test_economy_claim_tick.py` (6 tests → 7 tests)

| test | before (base `83cf837c`) | after |
|---|---|---|
| `test_quest_auto_claim_and_nudge_card_once` | FAIL alone (`second["nudged_groups"] == 1`, expected 0, line 79) and in the file run | **PASS** alone and in the file run |
| `test_cap_blocked_quest_nudges_not_vanishes` | FAIL alone (`summary["cap_blocked"] == 2`, expected 1, line 100) and in the file run | **PASS** alone and in the file run |
| `test_cap_blocked_welcome_quest_nudges_once_per_join_epoch` | — (new; FAILS on base, see above) | **PASS** alone and in the file run |
| other 4 tests | PASS | PASS |

Before: 4 passed / 2 failed / 0 skipped. After: **7 passed /
0 failed / 0 skipped**. The two fixed tests together after
the fix: 2 passed. No assertion weakened, no test skipped.

### Probes (worktree copy verified on every probe)

Before (`probe.py` / `probe_before.txt`): welcome keys
`welcome:1797595199` vs `welcome:1797595259` (unstable);
daily/weekly stable; slice-126 scenario pass 1
`cap_blocked 2, nudged_groups 1`, pass 2 `nudged_groups 1`,
2 cards.

After (`probe_after.py` / `probe_after.txt`):

- `_quest_period_key("welcome")` is `welcome:1797595199` at
  `NOW`, `NOW + 60`, and `NOW + 30d` — all equal. The raw
  `_period_key("welcome", …)` is unchanged (its contract is
  the caller passes the epoch).
- Slice-126 scenario: pass 1 `auto_claimed 0, cap_blocked 1,
  nudged_groups 1`, stamps
  `['cap:quest:7:helpful_3:2026-12-18']` (no phantom welcome
  stamp); pass 2 `cap_blocked 1, nudged_groups 0`, 1 card.
- **Boundary — daily is per-period, not forever**: a
  cap-blocked daily quest nudges once on day 1, is deduped on
  a second pass the same day, and re-nudges on day 2 once the
  member does the work again that day (the quest itself resets
  daily — yesterday's 3 answers do not complete it on day 2,
  so the day-2 pass with no new work correctly sends nothing;
  with 3 fresh answers it sends the second card).
- **Boundary — welcome is once ever**: a cap-blocked welcome
  quest sends 1 card on pass 1, still 1 card on pass 2, and
  still 1 card on a pass 30 days later.
- **No collision**: a second member with the same quest gets
  their own stamp
  (`cap:quest:8:welcome_be_helpful:welcome:1797595199`,
  distinct from member 7's) and their own card; member 7 is
  not re-nudged.

### Neighbours — economy files (6 files, 107 tests)

`test_group_economy_system.py`,
`test_group_economy_wiring.py`, `test_social_growth.py`,
`test_community_organs_wiring.py`,
`test_games_economy_branch.py`,
`test_batchb_economy_durability.py`.

| | before | after |
|---|---|---|
| collected | 107 | 107 |
| passed / failed / skipped | 106 / 1 / 0 | **106 / 1 / 0 — identical** |
| failure | `test_gshop_new_items_refuse_without_arg` (`test_games_economy_branch.py:956`, `assert 'needs' in …` — gshop refusal wording) | **identical name** |

The one failure is pre-existing at base and unrelated to
this slice (gshop wording, not the tick): it fails alone at
base too (`gshop_alone_before.txt`), same assertion.

### Neighbours — standard 9-file set (249 tests)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | 248 / 0 / 1 | **248 / 0 / 1 — identical** |

Identical. The skip is `test_9_boomplay_search_live` (live
Boomplay search unavailable: site_error), both sides.

### Ruff

| | before | after |
|---|---|---|
| `nomorals/community/economy_jobs.py` + `tests/test_economy_claim_tick.py` | 4 errors: `I001` (economy_jobs import block), `SIM114` (mining cooldown branches), `I001` (test import block), `F401` (`SimpleNamespace` unused) | **4 errors, identical codes** — `SIM114` shifted `:332` → `:345` from the added lines; no new finding on any changed line |
| `nomorals/community/group_economy.py` | 2 errors (`F401` `dataclasses.field`, `UP037`) | untouched — not in this slice's diff |

### Census gate

The new test moves the counts by construction (test functions
53,221 → 53,222; total lines 2,259,294 → 2,259,341, +47
non-blank non-comment lines: the new test plus the two
production lines; `nomorals/` lines 1,471,483 → 1,471,484).
Regenerated with the slice-142 one-step script
(`~/workspace/cap-sweep-scratch/s142/regen_census.py`,
`regen_before_doc.txt` / `regen_after_doc.txt` — identical
numbers, re-run after the doc edits): `README.md` (3 spots)
and `docs/SUITE_RUNTIME.md` (date/branch + census lines)
updated in the same commit; no `.py` file added or removed
between regen and commit; no stale figure remains in either
doc (grep for the old numbers returns nothing).

| | before | after |
|---|---|---|
| `tests/test_stale_numbers.py` (7 tests) | 1 failed — `53,222 test functions` not found in README (`stale_after_edit.txt`) | **7 passed** after regen (`stale_after.txt`) |

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s158/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s158/tmp`.

- Exit code: **0**, single attempt, 227 s (~3m47s), captured
  directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 76.0GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–157.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s158/doctor.log`.

## Leftovers

- **Latent same shape in `quest_progress` (`group_economy.py:1108`)**:
  the `kind == "quest"` branch compares
  `_period_key(q["period"], e.ts) == _period_key(q["period"], now)`
  — for a welcome-period quest with kind `quest` that would
  never match (raw ts vs raw ts). Unreachable today: the only
  kind-`quest` quest is `quest_master` (weekly), and no
  welcome quest has kind `quest`. If a welcome kind-`quest`
  quest is ever added, that branch needs the same
  `_quest_period_key` treatment. Named, not fixed — different
  code path, out of this slice's scope.
- **Pre-existing neighbour failure** (unchanged by this slice):
  `test_games_economy_branch.py::test_gshop_new_items_refuse_without_arg`
  — the gshop no-arg refusal says "what should the sticker
  show? …" while the test expects "needs" in the text. A
  wording pin of its own, for a gshop slice.
- **Live-box proof** (Telegram taps, user's Windows box) is not
  claimed — this VM only. The one-more-nudge cost of old
  `welcome:<raw-ts>` stamps (see "Old-stamp handling") will
  show as a single extra cap card on the first pass after
  this lands, then dedupes.
- `test_dynamic_imports_are_frozen` and the remaining
  layering violations are untouched by this slice.

## Scratch

`~/workspace/cap-sweep-scratch/s158/`: `owntests_before.txt` /
`owntests_before.xml` (6: 4/2/0), `alone1_before.txt` /
`alone2_before.txt` (each failing test alone at base),
`owntests_after.txt` / `owntests_after.xml` (7: 7/0/0),
`alone_after_*.txt` (each fixed test + the new test alone,
all pass), `two_after.txt` (the 2 fixed tests together),
`probe.py` / `probe_before.txt`, `probe_after.py` /
`probe_after.txt` (boundary + no-collision proofs),
`newtest_base.txt` (new test FAILS on pristine base at
`83cf837c`), `base-wt/` (pristine-base `git archive`
extraction), `econ_neigh_before.txt` / `.xml` (107: 106/1/0),
`econ_neigh_after.txt` / `.xml` (107: 106/1/0),
`gshop_alone_before.txt` (pre-existing failure alone at
base), `neigh9_before.txt` / `.xml` (249: 248/0/1),
`neigh9_after.txt` / `.xml` (249: 248/0/1, identical),
`ruff_before.txt` / `ruff_after.txt`, `stale_after_edit.txt`,
`regen_before_doc.txt` / `regen_after_doc.txt`,
`stale_after.txt` / `.xml` (7/7), `fix_draft.txt`,
`doctor.log`, `nm_home/` (fresh doctor home).
