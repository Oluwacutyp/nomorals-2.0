# Caps sweep — slice 159: close the pre-existing gshop no-arg refusal failure

## What this slice did

Closes the one pre-existing economy-neighbour failure slice 158
carried as-is: `tests/test_games_economy_branch.py::test_gshop_new_items_refuse_without_arg`
(line 949 at base, `assert "needs" in out`). Slice 158 labelled it a
"gshop no-arg refusal wording" failure — verified here, per tail, rather
than trusted: the label is half right. The wording is stale, but the
deeper story is a superseded contract, not a typo.

The test was written 2026-12-11 against a real refusal branch
(`"Custom Sticker needs a description: …"`). On 2026-12-12 the
`feat/social-community` merge (`be5cebec`) added the `_ARG_PROMPTS`
pending-ask branch *above* it: a bare `buy <item>` on an arg-gated item
no longer refuses — it asks for the argument, notes a `gshop_arg`
pending ask, and the buyer's plain-text reply completes the buy. That
branch returns first for every item in the refusal branch's tuple, so
the refusal branch became dead code the same day, and the test has
failed ever since. Production was right (no sparks move, the reply
states exactly what is missing); the test pinned the superseded
wording and the superseded premise ("refuse").

This slice therefore re-pins the test to the settled contract at full
strength — per-tail prompt, copyable command, pending-ask record,
unchanged balance, plus a completion leg proving the prompt is not a
dead end — renames it to say what it now pins, and removes the dead
refusal branch (and its now-false "refuse BEFORE the charge" comment)
so the stale contract cannot be re-pinned against again.

Worktree `~/workspace/nomorals-2.0-gc-s159`, base `e0a337d6`
(slice 158 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe).
`TMPDIR=~/workspace/cap-sweep-scratch/s159/tmp`.

## Diagnosis, with probe evidence

Probe: `~/workspace/cap-sweep-scratch/s159/probe.py`
(`probe_before.txt` / `probe_after.txt` — identical), run at base and
after, reusing the test file's own rig (`_gshop_rig`, `_gfund`,
`_gmsg`, `_GKEY`). Funded balance 305 in both runs.

| tail | `out` (verbatim, both runs) | `"needs" in out` | balance delta | pending ask left behind |
|---|---|---|---|---|
| `buy custom_sticker` | `what should the sticker show? Reply with it — or send \`/gshop buy custom_sticker <your answer>\`.` | False | 0 | `{'kind': 'gshop_arg', 'item_id': 'custom_sticker', 'by': '55', 'user_id': '55', ...}` |
| `buy custom_emoji` | `what should the emoji be? Reply with it — or send \`/gshop buy custom_emoji <your answer>\`.` | False | 0 | `{'kind': 'gshop_arg', 'item_id': 'custom_emoji', 'by': '55', 'user_id': '55', ...}` |
| `buy party_theme_vote` | `which party theme gets your double vote? Reply with it — or send \`/gshop buy party_theme_vote <your answer>\`.` | False | 0 | `{'kind': 'gshop_arg', 'item_id': 'party_theme_vote', 'by': '55', 'user_id': '55', ...}` |
| control: `buy party_theme_vote Afrobeats` | `🗳️ Double vote cast for **Afrobeats** — it now carries 2 vote(s). …` | — | −40 | — |

Per-tail verdicts — all three the same class, **(b) production right,
stale pin**:

- `custom_sticker`, `custom_emoji`, `party_theme_vote`: the no-arg
  path charges nothing (returns before `buy_status`), refuses nothing
  — it *prompts*, and the prompt states exactly what is missing plus
  the copyable command to finish the buy. The word `"needs"` is
  absent only because the live wording asks a question instead of
  stating a requirement. No money moves, no crash, no silent swallow.
  The test's real invariants (reply demands the missing argument;
  balance unchanged) hold in substance; only the pinned word is gone.

Why the prompt, not a refusal, is the settled contract — three pieces
of evidence, not a guess:

1. The `_ARG_PROMPTS` branch's own comment: "A bare buy tap on an
   arg-gated item asks for the argument instead of refusing: the
   buyer's plain-text reply completes the buy (pending ask), and the
   copyable command stays visible." The resolver backs it up:
   `_resolve_pending_ask` (`runtime_group.py:18279`, kind
   `gshop_arg`) re-enters `_control_gshop` with the answer folded
   into the tail, one-shot, buyer-only.
2. The shop's own buttons make refusal unworkable: the shelf authors
   a `Buy <name> · <cost>` button (`gshop buy <item>`) for every
   affordable item, with no argument slot — a button tap IS a bare
   buy. Refusing it would strand every tap; prompting completes it.
3. History (`git log -S`): the `"needs a description"` branch landed
   in `1bd0b35d` (2026-12-11, same round as the test, `d5002753`,
   which added only the test file); the pending-ask branch landed in
   the `be5cebec` merge (2026-12-12), after the test. The test never
   passed after that merge — it pins pre-merge wording.

The dead branch, proved unreachable: the `_ARG_PROMPTS` check
(`item_id in _ARG_PROMPTS and not arg`) sits immediately above the
refusal check (`item_id in ("custom_sticker", "custom_emoji",
"party_theme_vote") and not arg`), and all three items are in
`_ARG_PROMPTS` — so for a bare buy of any of them the first branch
always returns first. The `"needs a description"` / `"needs a theme"`
strings occur nowhere else in the repo (no test, no doc, no help text
pins them), so nothing else depended on the dead branch.

Other arg-gated items on the same path: `dj_request` and
`nickname_change` are also in `_ARG_PROMPTS`, so they prompt the same
way and never charge for nothing — no same-root-cause hole elsewhere
in the buy path. The `dj_request`/`nickname_change` prompts were not
re-pinned (no test pins them); out of this slice's scope.

Choice made, and why: re-pin the test rather than warp production to
the stale word. The live wording already says what is needed, clearly
("what should the sticker show? … or send `/gshop buy custom_sticker
<your answer>`") — it is not gibberish, so there is nothing to fix in
production's wording. Adding "needs" to the prompt just to satisfy an
old pin would be pinning production to a test word, backwards. The
production change is instead the removal of the dead branch that the
stale pin was written against.

## What changed

| file | change |
|---|---|
| `tests/test_games_economy_branch.py` | `test_gshop_new_items_refuse_without_arg` → `test_gshop_new_items_ask_for_arg_without_arg` (line 949): per-tail settled prompt asserted, plus the copyable `/gshop buy <item> <your answer>` command, plus the pending-ask record (`kind == "gshop_arg"`, `item_id`, `by == "55"`), plus the unchanged-balance assertion kept at full strength, plus a completion leg — the pending `party_theme_vote` ask answered with plain text `"Afrobeats"` via `_resolve_pending_ask` casts the double vote and charges exactly 40. A comment records the old name and why it changed. No assertion weakened, no test skipped. |
| `nomorals/agents/partner/runtime_group.py` | `_control_gshop`: deleted the unreachable no-arg refusal branch (the `usage` dict with the `"needs …"` strings, ~20 lines) and corrected the stale comment above `_ARG_PROMPTS` ("refuse BEFORE the charge" → "ask BEFORE the charge"). No behaviour change: the branch could never execute. |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (see "Census gate"). |

Nothing else touched: not the clock ratchet pin, not the layering
file, not `test_dynamic_imports_are_frozen`, not slice 158's
economy-tick fix, not any other test.

## Before / after

### The file — `tests/test_games_economy_branch.py` (44 tests)

| | before | after |
|---|---|---|
| full file | 43 passed / **1 failed** / 0 skipped (`file_before.txt`) | **44 passed** (`file_after.txt`, 20.06 s) |
| failing test alone | FAILED at `:956`, `assert 'needs' in 'what should the sticker show? Reply with it — or send \`/gshop buy custom_sticker <your answer>\`.'` (`alone_before.txt`) | renamed test alone: **passed** (`alone_after.txt`) |

### Probe — per-tail refusal + zero balance delta, argued buy intact

`probe.py` before vs after: identical `out` strings for all three
bare tails, balance delta 0 for each, correct `gshop_arg` pending ask
each time; the argued control buy still succeeds and charges −40.
The dead-branch removal changed no observable behaviour.

### Pristine-base check for the re-pinned test

The re-pinned test **passes** against pristine base production
(`e0a337d6`, `git archive` extraction in `base-wt/`, new test file
overlaid, `nomorals.__file__` verified as the extraction,
`newtest_base.txt`). That is the expected outcome here, not a gap:
this is a stale-pin fix, not a production-bug fix — production was
already correct at base, so a test pinning the settled contract must
pass on base. The OLD test is the one that fails on base (proven by
`alone_before.txt` / `file_before.txt` at base). No new test was added
that needs a fail-on-base proof; the rename keeps the count at 44.

### Neighbours — economy files (6 files, 107 tests)

`test_group_economy_system.py`,
`test_group_economy_wiring.py`, `test_social_growth.py`,
`test_community_organs_wiring.py`,
`test_games_economy_branch.py`,
`test_batchb_economy_durability.py`.

| | before | after |
|---|---|---|
| collected | 107 | 107 |
| passed / failed / skipped | 106 / **1** / 0 | **107 / 0 / 0** |
| failure | `test_gshop_new_items_refuse_without_arg` (`:956`, `assert 'needs' in …`) | **gone — everything else identical** |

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

Identical. The skip is `test_9_boomplay_search_live` (live Boomplay
search unavailable: `http_403`), confirmed alone after
(`skip_after.txt`), both sides.

### Ruff

| | before | after |
|---|---|---|
| `nomorals/agents/partner/runtime_group.py` + `tests/test_games_economy_branch.py` | 65 errors: 37 `I001`, 7 `F401`, 6 `SIM105`, 5 `F541`, 3 `SIM102`, 2 `SIM108`, 2 `F841`, 2 `B007`, 1 `SIM113` | **65 errors, identical codes and counts** (`ruff_before.txt` / `ruff_after_full.txt`) — no finding on any changed line |

All 65 are pre-existing; none is on a line this slice touched.

### Census gate

The dead-branch removal moves the counts by construction (test
functions 53,222 → 53,222, unchanged — a rename; total lines
2,259,341 → 2,259,340; `nomorals/` lines 1,471,484 → 1,471,467).
Regenerated with the slice-142 one-step script
(`~/workspace/cap-sweep-scratch/s142/regen_census.py`,
`regen_before_doc.txt` / `regen_after_doc.txt` — identical numbers,
re-run after the doc edits): `README.md` (3 spots: line 50 branch,
lines 233–235 numbers + branch, line 262 branch) and
`docs/SUITE_RUNTIME.md` (date/branch + census lines) updated in the
same commit; no `.py` file added or removed between regen and commit;
no stale figure remains in either doc (grep for the old numbers and
`slice158` returns nothing).

| | before | after |
|---|---|---|
| `tests/test_stale_numbers.py` (7 tests) | — (not run pre-regen; numbers had moved) | **7 passed** after regen (`stale_after.txt`) |

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s159/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s159/tmp`.

- Exit code: **0**, single attempt, 241 s (~4m1s), captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 75.8GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–158.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s159/doctor.log`.

## Leftovers

- **Live-box proof** (Telegram taps, user's Windows box) is not
  claimed — this VM only. The pending-ask completion leg is proven
  in the rig (`_resolve_pending_ask` → double vote cast, −40); the
  real-Telegram tap-through of a bare buy button → prompt → reply →
  charge is still owed on the user's box.
- **`dj_request` / `nickname_change` no-arg prompts** share the same
  pending-ask branch and are unpinned by any test; if a later slice
  wants them pinned, the shape is this slice's test.
- The old test name survives only in this slice's test comment
  (provenance) and in older slice docs (historical record) — both
  intentional, not stale references.
- `test_dynamic_imports_are_frozen` and the remaining layering
  violations are untouched by this slice.

## Scratch

`~/workspace/cap-sweep-scratch/s159/`: `alone_before.txt` (failing
test alone at base), `alone_after.txt` (renamed test alone, pass),
`file_before.txt` (44: 43/1/0) / `file_after.txt` (44: 44/0/0),
`probe.py` / `probe_before.txt` / `probe_after.txt` (identical
per-tail outs, zero balance deltas, argued buy −40),
`econ_neigh_before.txt` (107: 106/1/0) /
`econ_neigh_after.txt` (107: 107/0/0),
`std_neigh_before.txt` / `std_neigh_after.txt` (249: 248/0/1 both),
`skip_after.txt` (the one skip, `http_403`, alone),
`ruff_before.txt` / `ruff_after.txt` / `ruff_after_full.txt` (65
errors, identical codes), `regen_before_doc.txt` /
`regen_after_doc.txt` (identical numbers), `stale_after.txt` (7/7),
`doctor.log` (exit 0, 241 s), `base-wt/` (pristine-base `git archive`
extraction at `e0a337d6`) / `newtest_base.txt` (re-pinned test passes
on base production), `nm_home/` (isolated doctor home), `tmp/`
(pytest `TMPDIR`).
