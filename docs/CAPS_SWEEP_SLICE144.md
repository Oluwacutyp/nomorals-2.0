# Caps sweep — slice 144: re-pin the stale `KNOWN_VIOLATIONS` pins

## What this slice did

Slice 143's own-test set (`test_slice141_dynamic_imports.py` +
`test_update_health_layering.py` + `test_gapfix_updategate.py`,
15 tests) ran 12 passed / 3 failed, with identical failure
names/lines before and after its speedup — pre-existing staleness
in two old pins of the live grandfathered set, not a regression.
This slice re-pins those two pins to the live set, with per-pair
evidence: every pair in the union of the live set and the old pins
was classified from the live scan (see the table below) instead of
bulk-replacing the pins with the scan output.

No production code touched, no `MODULE_PINS`/`LAYERS` pin changed,
no assertion weakened, nothing skipped, no layering scan machinery
touched, no new test added. The 3 failing own-tests now pass, the
layering file stays green (35/35), and `test_16_layering_green`
still passes.

Worktree `~/workspace/nomorals-2.0-gc-s144`, base `b9ca7ae4`
(slice 143 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe).
`TMPDIR=~/workspace/cap-sweep-scratch/s144/tmp`.

## Method

1. Re-measured at base first: the own-test set (12/3, the same 3
   failure names/lines as slice 143), the layering file (35/0),
   `test_16_layering_green` alone (PASS), and the 9-file neighbour
   set (249/0/1) — all numbers in the Before / after section.
2. Read `tests/test_layering.py` (`KNOWN_VIOLATIONS`,
   `scan_layering`, `test_no_upward_imports`) and the two stale
   pins (`EXPECTED_BASELINE` in
   `tests/test_update_health_layering.py`,
   `KNOWN_AT_1686B544` in `tests/test_gapfix_updategate.py`) to
   understand the gate: `scan_layering` returns `(new_lines,
   known_lines, seen_pairs, scanned)`; a pair in
   `KNOWN_VIOLATIONS` is grandfathered (its lines land in
   `known_lines`); a violating pair NOT in the set lands in
   `new_lines` and fails both the suite test and the health gate
   (`nomorals/os/update.py` applies subset semantics: healthy
   when `new_lines` is empty, however many grandfathered lines
   remain — or stop occurring). The suite's
   `test_no_upward_imports` additionally ratchets staleness: a
   `KNOWN_VIOLATIONS` pair whose importer is scanned but which no
   longer occurs fails until the pin is removed.
3. Ran a classification probe (`classify_probe.py`) that calls the
   live `scan_layering()` once and, for every pair in
   (live `KNOWN_VIOLATIONS`) ∪ (old pins), records its live lines
   and, for old-only pairs, whether the import still exists and
   the importer/target layers now. That probe — not the failure
   text — is the evidence for the table below.
4. Re-pinned the two consumer pins to the live set, fixed the one
   health-detail string (`"18 known grandfathered, 0 new"` → 34)
   and the one canned discard in the subset-semantics test (it
   discarded a pair that is no longer in the baseline), and
   re-ran everything.

## Live scan (probe `classify.txt`, base `b9ca7ae4`)

`scan_layering()` over the whole tree (3,280 modules scanned):
**0 new lines, 34 known lines, 21 seen pairs**, live
`KNOWN_VIOLATIONS` = 21 pairs. The health gate reports
`"layering ok: 34 known grandfathered, 0 new"`. The 0 new lines
is the anti-re-grandfathering proof: no violating pair exists
outside the live set, so re-pinning the live set re-grandfathers
nothing new. `KNOWN_VIOLATIONS` == `KNOWN_VIOLATION_EXPIRY` keys
(all 21 dated 2027-06-30), so no expiry work was needed.

## Per-pair classification

### Live pairs — keep / re-pin (21 pairs, 34 lines)

Every pair below is in the live `KNOWN_VIOLATIONS` set AND in the
live scan's `seen_pairs`, with the listed live violation lines —
all (a) still live grandfathered violations. Of the 21, 2 were
already in the old pins (keep) and 19 joined the live set in
slices 109–141 without the consumer pins being updated (re-pin).

| importer → target | live lines | lines |
|---|---|---|
| `nomorals.agents.benchmark` → `nomorals.cli` (L5→L7) | `agents/benchmark.py:963` | 1 |
| `nomorals.community.group_exchange` → `nomorals.games.economy` (L4→L5) | `community/group_exchange.py:331, 405, 441, 459, 499, 532` | 6 |
| `nomorals.community.group_gangs` → `nomorals.games.join_codes` (L4→L5) ★ | `community/group_gangs.py:1325` | 1 |
| `nomorals.media.trendclip.exhibitor` → `nomorals.museum` (L4→L5) | `media/trendclip/exhibitor.py:24` | 1 |
| `nomorals.memory.total_recall` → `nomorals.partner.chat_profile` (L3→L5) | `memory/total_recall.py:408` | 1 |
| `nomorals.music.download` → `nomorals.connectors.spotify` (L4→L5) | `music/download.py:554` | 1 |
| `nomorals.music.search` → `nomorals.connectors.soundcloud` (L4→L5) | `music/search.py:149` | 1 |
| `nomorals.music.search` → `nomorals.connectors.spotify` (L4→L5) | `music/search.py:139` | 1 |
| `nomorals.music.search` → `nomorals.connectors.wiring` (L4→L5) | `music/search.py:140` | 1 |
| `nomorals.os.update` → `nomorals.os.verify_install` (L5→L6) ★ | `os/update.py:114` | 1 |
| `nomorals.social.chat.tgbot_buttons` → `nomorals.games.fairness` (L4→L5) | `social/chat/tgbot_buttons.py:296` | 1 |
| `nomorals.social.chat.tgbot_buttons` → `nomorals.games.skills` (L4→L5) | `social/chat/tgbot_buttons.py:297` | 1 |
| `nomorals.social.chat.tgbot_buttons` → `nomorals.games.titles` (L4→L5) | `social/chat/tgbot_buttons.py:317` | 1 |
| `nomorals.storage.artifacts` → `nomorals.archives` (L2→L4) | `storage/artifacts.py:1086, 1116` | 2 |
| `nomorals.storage.backup` → `nomorals.archives` (L2→L4) | `storage/backup.py:553, 581` | 2 |
| `nomorals.tools.economy` → `nomorals.games.achievements` (L4→L5) | `tools/economy.py:409` | 1 |
| `nomorals.tools.economy` → `nomorals.games.economy` (L4→L5) | `tools/economy.py:90, 104, 298, 351, 493` | 5 |
| `nomorals.tools.economy` → `nomorals.games.gear` (L4→L5) | `tools/economy.py:353` | 1 |
| `nomorals.tools.economy` → `nomorals.games.players` (L4→L5) | `tools/economy.py:59, 75` | 2 |
| `nomorals.tools.economy` → `nomorals.tools.games` (L4→L5) | `tools/economy.py:152` | 1 |
| `nomorals.tools.mcp_client` → `nomorals.api.mcp_server` (L4→L7) | `tools/mcp_client.py:2117, 2203` | 2 |

★ = already in the old 16-pair pins (keep). The other 19 are
re-pins. Line counts sum to 34, matching the health detail.

### Old-only pairs — remove (14 pairs, debt closed)

Every pair below is in the old 16-pair pins but NOT in the live
`KNOWN_VIOLATIONS` and NOT in the live scan's `seen_pairs` — (b)
gone because the underlying violation was resolved in slices
109–141. In all 14 cases the import still exists (the probe's
`still_imports=True` for every one) but is no longer upward: the
layers/pins were adjudicated so target layer ≤ importer layer.
Re-pinning any of them would be wrong — the suite's stale
ratchet in `test_no_upward_imports` would fail on a pinned pair
that no longer occurs (which is exactly why the live set dropped
them).

| pair (old pin only) | layers now (importer → target) | why it no longer violates |
|---|---|---|
| `nomorals.agency.failures` → `nomorals.core` | L1 → L1 | same layer (failures pinned L1) |
| `nomorals.anime.present` → `nomorals.social.chat.tgbot_buttons` | L4 → L4 | same layer |
| `nomorals.anime.present` → `nomorals.social.chat.typography` | L4 → L4 | same layer |
| `nomorals.anime.transport` → `nomorals.core.http` | L4 → L1 | downward |
| `nomorals.identity.chat` → `nomorals.core.logging_setup` | L1 → L1 | same layer (chat pinned L1) |
| `nomorals.identity.chat` → `nomorals.core.tool_render` | L1 → L1 | same layer |
| `nomorals.museum` → `nomorals.agents.apkforge.museum` | L5 → L5 | same layer |
| `nomorals.museum` → `nomorals.characters.store` | L5 → L4 | downward |
| `nomorals.museum_failures` → `nomorals.core` | L1 → L1 | same layer (pinned L1) |
| `nomorals.music_sources.live` → `nomorals.media.download_orchestrator` | L4 → L4 | same layer |
| `nomorals.music_sources.live` → `nomorals.media.playback` | L4 → L4 | same layer |
| `nomorals.music_sources.live` → `nomorals.media.resolver` | L4 → L4 | same layer |
| `nomorals.music_sources.registry_bridge` → `nomorals.media.source_registry` | L4 → L4 | same layer |
| `nomorals.music_sources.registry_bridge` → `nomorals.storage.kv` | L4 → L2 | downward |

Summary: **2 keep, 19 re-pin, 14 remove** — 16 pinned pairs →
21 live pairs (34 lines); the only survivors from the 1686b544
pin are `group_gangs → join_codes` and `os.update →
verify_install`.

## What changed

| File | Change |
|---|---|
| `tests/test_update_health_layering.py` | `EXPECTED_BASELINE` re-pinned 16 → 21 pairs (the live set, with the history comment updated); health-detail assertion `"18 known grandfathered, 0 new"` → `"34 known grandfathered, 0 new"`; the subset-semantics test's canned discard changed from `("nomorals.museum", "nomorals.characters.store")` (no longer in the baseline) to `("nomorals.os.update", "nomorals.os.verify_install")` (in it) — the 14-known-lines canned data and its assertion are unchanged. |
| `tests/test_gapfix_updategate.py` | `KNOWN_AT_1686B544` re-pinned 16 → 21 pairs and renamed `KNOWN_AT_B9CA7AE4` (the old name embedded a commit the set no longer matches), with the history comment updated; the D2 assertion now compares against the renamed pin. |
| `README.md`, `docs/SUITE_RUNTIME.md` | Census re-derived (the re-pin edits add 8 non-blank non-comment lines: 2,258,812 → **2,258,820**; test functions stay 53,220 — no test added or removed). |
| `docs/CAPS_SWEEP_SLICE144.md` | This doc. |

No production code touched, no `MODULE_PINS`/`LAYERS` pin
changed, no assertion weakened (the two set-equality assertions
still compare against a literal pin; the health-detail string
still asserts the exact live count), nothing skipped, no new test
added. `tests/test_layering.py` itself is untouched — the live
`KNOWN_VIOLATIONS` set and its expiry map were already correct;
only the two consumer pins behind it were stale. (Its header
comment still says "13 pairs, 15 violation lines at bf9afba" —
that is the set's origin history, not a live claim;
`ARCHITECTURE.md` already carries the live "21 grandfathered
pairs".)

## Before / after

### Own tests (15 tests)

`test_slice141_dynamic_imports.py`,
`test_update_health_layering.py`, `test_gapfix_updategate.py`.

| | before (base `b9ca7ae4`) | after |
|---|---|---|
| passed / failed | 12 / **3** | **15 / 0** |
| failures (before, identical to slice 143) | `test_baseline_pairs_are_the_accepted_set`, `test_health_layering_green_on_real_tree`, `test_known_violations_untouched_by_this_lane` | none |
| elapsed | 64 s wall (62.9 s pytest) | **59 s wall (57.7 s pytest)** |

### `tests/test_layering.py` (35 tests)

| | before | after |
|---|---|---|
| passed / failed | 35 / 0 | **35 / 0** |
| elapsed | 97 s wall (95.9 s pytest) | **78 s wall (76.9 s pytest)** |

### `test_16_layering_green` alone

| | before | after |
|---|---|---|
| result | PASS | **PASS** |
| elapsed | 93 s wall (92.4 s pytest) | **76 s wall (75.4 s pytest)** |

### Neighbours (9 files)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | 249 / 0 / 1 | **249 / 0 / 1 — identical verdicts** |
| skipped | `test_9_boomplay_search_live` (live Boomplay search unavailable, http_403) | **identical name** |
| elapsed | 292 s wall (287.9 s pytest) | **269 s wall (267.1 s pytest)** |

### Census (the +8 lines, not a new test)

No test was added or removed — the test count is unchanged at
53,220. The re-pin edits themselves add 8 non-blank, non-comment
lines (21-pair literals replace 16-pair ones, minus two collapsed
tuple continuations), so `test_stale_numbers.py` failed once
after the edits (`'2,258,820 non-blank' not found`, 6/1) exactly
as designed. Regenerated with slice 142's one-step command
(`regen_census.py`, `regen_after.txt`): test functions 53,220,
test files 2,555, total files 5,862, total lines 2,258,812 →
**2,258,820**, `nomorals/` files 3,280 / lines 1,471,444 — all
else unchanged. Pasted into README.md (3 spots) and
`docs/SUITE_RUNTIME.md` (date/branch line + 1 spot); no stale
figure remains in either doc (grep for `2,258,812` / `slice143`
returns nothing). No `.py` file was added/removed between running
the regeneration and committing.

`tests/test_stale_numbers.py` + `tests/test_audit_fix_docs.py`
(22 tests combined): **22 / 0 after** (`stale_after2.txt` /
`.xml`, 29 s, exit 0). `test_audit_fix_docs.py` alone was 15 / 0
after the re-pin (`audit_docs_after.txt` / `.xml`, 24 s).

### Ruff on touched files

- Before: **0 errors** (`ruff_before.txt`, base copies via
  `git show HEAD:`).
- After: **0 errors — identical** (`ruff_after.txt`). No new
  ruff error was introduced.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s144/nm_home`), run from inside
the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s144/tmp`.

- Exit code: **0**, 308 s (~5.1 min), captured directly from the
  foreground run, first attempt (no restart kill).
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok).
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–143.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s144/doctor.log`.

## Leftovers

- The grandfathered set itself is still 21 pairs / 34 lines with
  a 2027-06-30 repair-by date on every pair — the debt is tracked,
  not repaired. The owner's standing ruling (2026-10-25) is to
  leave it in place; repairing any pair means removing it from
  `KNOWN_VIOLATIONS` *and* updating both consumer pins in the
  same change (they now both equal the live set, so a repair that
  updates one but not the other fails loudly instead of drifting
  silently — which is how this slice's staleness happened).
- `tests/test_layering.py`'s header comment still records the
  set's bf9afba origin ("13 pairs, 15 violation lines"); if a
  future slice wants the live count there too, that is a comment
  edit, not a behaviour change.
- `test_stale_numbers.py` will go stale again by construction on
  the next slice that moves a count; the one-step regeneration is
  `~/workspace/cap-sweep-scratch/s142/regen_census.py` (see slice
  142's doc).

## Files changed

- `tests/test_update_health_layering.py` — `EXPECTED_BASELINE`
  re-pinned 16 → 21 pairs, health-detail string 18 → 34 known
  lines, canned discard swapped to a live baseline pair.
- `tests/test_gapfix_updategate.py` — `KNOWN_AT_1686B544`
  re-pinned 16 → 21 pairs, renamed `KNOWN_AT_B9CA7AE4`.
- `README.md` — census re-derived (3 spots: 2,258,812 →
  2,258,820, branch slice143 → slice144).
- `docs/SUITE_RUNTIME.md` — census re-derived (date/branch line
  + 1 spot).
- `docs/CAPS_SWEEP_SLICE144.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s144/` —
  `baseline.sh` / `own_before.txt` / `.xml` (15: 12/3, 64 s) /
  `layering_before.txt` / `.xml` (35: 35/0, 97 s) /
  `test16_before.txt` / `.xml` (1 passed, 93 s) /
  `neighbours_before.txt` / `.xml` (249: 249/0/1, 292 s),
  `classify_probe.py` / `classify.txt` (live scan 0 new / 34
  known / 21 seen pairs; per-pair lines and old-pair layers),
  `verify.sh` / `own_after.txt` / `.xml` (15: 15/0, 59 s) /
  `layering_after.txt` / `.xml` (35: 35/0, 78 s) /
  `test16_after.txt` / `.xml` (1 passed, 76 s) /
  `neighbours_after.txt` / `.xml` (249: 249/0/1, 269 s) /
  `stale_after.txt` / `.xml` (7: 6/1, the +8-line drift) /
  `audit_docs_after.txt` / `.xml` (15: 15/0, 24 s) /
  `stale_after2.txt` / `.xml` (22: 22/0, 29 s),
  `ruff_before.txt` / `ruff_after.txt` (0 errors, identical),
  `regen_after.txt` (census 53,220 / 2,258,820),
  `base-files/` (base copies of the two touched test files for
  the ruff before-run), `doctor.log` (exit 0, 308 s, first
  attempt), `nm_home/` (fresh doctor home), `tmp/` (`TMPDIR`).
