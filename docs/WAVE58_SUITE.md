# Wave 58 — suite queue root-fixes + campaign resume slice (2026-12-24)

Status: **NOT GREEN — campaign INCOMPLETE.** Full-suite green remains
owed and is not claimed. The wave-57 queue of 15 is root-fixed in
the live tree (verified per file below); the campaign slice ran
from a pre-fix HEAD snapshot in parallel, so those fixes are NOT
inside the frozen chunk record until their chunks re-run.

## Campaign slice

Base `c270225f` (wave 57). Snapshot isolated from concurrent
builders (`git archive HEAD` to
`~/workspace/suite-runs-w58/snapshot`, taken BEFORE this slice's
fixes; concurrent accounts/trial/family edits landed in the live
tree during the run, none entered the snapshot), frozen-plan
campaign resumed in place (`~/workspace/suite-runs-w38/campaign`).
HOME/NM_HOME under `~/workspace` this time (`/tmp` is a 512M
tmpfs and filled during wave 57):

```
env -i HOME=~/workspace/suite-runs-w58/home \
  NM_HOME=~/workspace/suite-runs-w58/home/nm PATH=/usr/bin:/bin \
  ~/workspace/nomorals-sandbox/venv/bin/python \
  ~/workspace/suite-runs-w58/snapshot/scripts/suite_shards.py \
  --root ~/workspace/suite-runs-w58/snapshot \
  --python ~/workspace/nomorals-sandbox/venv/bin/python \
  --out ~/workspace/suite-runs-w38/campaign \
  --shards 6 --parallel 2 --chunk-files 15 --chunk-timeout 600 \
  --deadline-seconds 540 --resume
```

Result: exit 2 INCOMPLETE, **89/156 chunks, 1,298/2,279 files,
executed 27,257, passed 26,576, failed 468, errors 28, skipped
185, wall 686 s** (was 87/156, 1,269 files, 26,737 executed,
26,055 passed, 469 failed, 28 errors, 185 skipped). Net delta:
+2 chunks, +29 files, +520 executed, +521 passed, −1 failed,
+0 errors, +0 skipped. Recorded totals still carry pre-fix
failures inside frozen chunk summaries until those chunks re-run.

Chunks run this slice:

- shard3-chunk007: failed, 299 executed, 297 passed, 2 failed,
  231 s. (new)
- shard3-chunk008: failed, 296 executed, 293 passed, 3 failed,
  311 s. (new)
- shard0-chunk013: re-ran and replaced its stale summary —
  293 executed, 290 passed, 1 failed, 2 skipped, 291 s. Its sole
  failure is the wave36 `wa.channel_stats` honest-partial pin,
  root-fixed in the live tree below (snapshot predates the fix).
  The replacement accounts for the delta arithmetic (the prior
  summary carried more executed/failed than the re-run).
- shard0-chunk021 re-ran its bisected leaves again: 220/220
  passed, but the chunk still records `timeout` — the
  single-file leaf `tests/test_infrastructure.py` again produced
  0 executed and was killed at its leaf budget. It remains in
  the incomplete list.

Frozen-plan note: 648 test files added since the campaign started
are NOT in this campaign (2,927 `test_*.py` in the snapshot vs
2,279 planned); they belong to the next campaign.

## Wave-57 queue (15) — root-fixed, law settled per class

All fixes verified in the isolated sandbox venv (`env -i`,
workspace HOME) against the live tree. No quarantine, no
suppression; in each class the wrong side moved. No queue item
touched accounts/trial/family scopes.

- **presp2_menus 6.** (a) Glyph pins ×2: the menu card composes
  section titles/counts in the HELP surface fonts
  (`surface_name('help', …)` in `control._menu_home_card`,
  per-surface font law 2026-12-06); the test pinned the games
  script (`design.name`). Test now pins the help-surface forms.
  (b) Stranger home: `/start` ≠ `/menu` by deliberate law — a
  chat's FIRST `/start` appends the once-ever onboarding note +
  Start-here row (`_help_first_run_row`); `/menu` never does.
  Pin now asserts the shared home, the appended note/row, and
  that a second `/start` equals `/menu` exactly. (c) `_FakeRec`
  ×2: real records carry a `label` slot; fixture now does too.
  (d) Markup reply: helpdouble law (2026-12-02) routes
  markup-bearing long replies through the reader edition too;
  pin updated (routed page 1, head preserved, next-part pointer,
  no `(i/n)` labels, no raw wall).
- **Registry-law family 6** (gapfix_launcher_assets 3,
  ws4p1_explore_substrate 2, studio_color 1): a bare registry is
  deny-closed by design — production calls carry Devon's owner
  grant from context. Tests now call with
  `capabilities=CapabilitySet.all()`, enforcement ON (never
  `enforce=False`). Masked second layer in launcher_assets: the
  tool's `{"ok": False, "error": …}` dicts are converted by the
  registry to `Err` under CR-10 law; the test's `_call` unwrapped
  `.value` (None) blindly. `_call` now surfaces the Err reason in
  the tool's own shape so refusal pins assert the real error.
  Sibling found in this slice's new chunks and fixed the same
  way: `test_research_deep` registry end-to-end (nested
  web_search/web_fetch inherit the grant), 1 passed.
- **wave35_platform 2 + stale siblings.** Wave 45 deliberately
  promoted ten more partials (159/18 → 169/8 implemented/partial)
  and flipped the wave40–44 pins but missed six older files.
  Counts pins updated in wave26/35/36/37/38/39 test files (test
  files only; parity catalog untouched — integrator scope).
  Masked siblings behind the count assert: honest-partial lists
  in wave35 (now exactly the eight owner-client/account-surface
  rows still partial), wave36 (`wa.channel_stats` was the last
  holdout), wave37 (wa.sticker_maker / wa.view_once_receive /
  wa.voice_transcription), wave38 (wa.reminders /
  wa.ai_summary_translate / tg.privacy /
  tg.collectible_usernames) — all ten rows in each set are
  implemented in the catalog with live-proof owed in remedy, and
  `verify_evidence(ROOT) == []` holds. `dc.clyde_ai` wiring is
  implemented since wave 45 (wiring follows catalog); pin moved,
  `wa.chat_lock` stays partial.
- **booksprobe_deadline 1, semantic — validation did not
  loosen.** `deadline_s=0` still raises `SearchError`.
  `probe_timeout_s=0` is the documented "no per-probe deadline"
  knob (`NM_SEARCH_PROBE_TIMEOUT_S` 0 = unlimited; the probe
  phase budget still caps the phase; validation is `>= 0`). The
  pin predated the knob. Test now pins: negative probe timeout
  rejected, `0` runs and returns cleanly.

Verification (isolated, live tree): presp2_menus +
booksprobe_deadline + gapfix_launcher_assets + wave35_platform
whole files — **65 passed, 1 skipped, 2 subtests passed**;
ws4p1_explore_substrate + studio_color whole files — **78
passed**; the five sibling count nodes (wave26/36/37/38/39) —
**5 passed**; research_deep node — **1 passed**.

Files touched (12, all tests): `tests/test_presp2_menus.py`,
`tests/test_gapfix_launcher_assets.py`,
`tests/test_ws4p1_explore_substrate.py`,
`tests/test_studio_color.py`, `tests/test_wave35_platform.py`,
`tests/test_wave26_platform_gaps.py`,
`tests/test_wave36_platform.py`, `tests/test_wave37_platform.py`,
`tests/test_wave38_platform.py`, `tests/test_wave39_platform.py`,
`tests/test_booksprobe_deadline.py`, `tests/test_research_deep.py`.
Nothing in accounts, trial, family, census, control, parity, or
README. Left uncommitted for the integrator.

## New-failure queue (4 remaining of 5, classified, not fixed)

From shard3-chunk007/008 (the fifth, research_deep, is fixed
above; shard0-chunk013's failure is the wave36 pin fixed above):

- **agents_agent_loop_failures 1** (shard3-chunk007), semantic:
  `DecideMind.decide()` got an unexpected keyword argument
  `message` — call-site/signature drift in the agent loop;
  settle which side owns the contract before moving either.
- **caps_slice29 1** (shard3-chunk008): deleted-dead-constants
  pin — `_MAX_ROWS` (arena/rich_list.py), `DAILY_STREAK_CAP`
  (community/group_economy.py), `MAX_ROWS`
  (designux/wave47_emission.py) exist again; settle whether
  these are live constants reusing dead names or real
  resurrections. Census-adjacent — left for the integrator.
- **label_slice3 2** (shard3-chunk008): pitch-score test raises
  `RuntimeError: no DiffSinger voicebank found` under the
  isolated campaign HOME (optional-asset gating class — the test
  should gate on the bank's presence like other optional stacks,
  or the fixture should fake it); chain test's bed stage never
  reaches the label beat stage (`engine` missing) — settle
  whether that is the same missing-bank cascade or a real
  delegation break.

## Owed (named, not claimed)

67 chunks remain in the frozen record (including
shard0-chunk021's timeout leaf `test_infrastructure.py`);
recorded 468-failure + 28-error totals include pre-fix classes
(including the 15 fixed above) until chunks re-run; the 4
failures above are queued, not fixed; the next campaign must
include post-plan test files (2,927 in snapshot vs 2,279 planned,
648 excluded by the frozen plan); full-suite green.
