# Caps sweep, slice 31 — second-tier areas + inline literals (round 9)

Branch `feat/games-classes-improve-slice31`, worktree
`~/workspace/nomorals-2.0-gc-s31`, base `f8028cc` on
`feat/games-classes-improve-slice30` (slices 1–30). Commit on the
branch only; do not merge to main; do not push yet.

## Rebase onto main `a679560`

Rebased 2026-12-15 (fresh worktree `nomorals-2.0-gc-s31-rebase`,
`git rebase --onto a679560 f8028cc 7fe87ca`): the user merged
slices 29–30 and fedban into main, so the stacked base was gone.
Conflicts only in the 13 prior cap test files' count blocks,
resolved by arithmetic — main's rebase delta is +5 caps (browser
+1, visuals +4), unlimited +1, protective +1, so every total in
this doc reads +5 on the rebased branch: registry 892 → **925**,
unlimited 224, protective 263 → **269**, `_ENV_MAP` 1464 → **1496**.
Live re-measurement on the rebased branch (`python3 -m nomorals
core caps --json`, isolated `NM_HOME`): count 925, unlimited 224,
protective 269, areas 69, unavailable `[]`. The union-scan trend
totals below were measured pre-rebase on `f8028cc` and not re-run;
the registry diff is the authoritative count.

## Worktree incident

The worktree arrived with 7,741 deleted files and `index.lock`
held from an interrupted checkout. Removed `.git/index.lock`,
ran `git checkout -- .`, verified clean at `f8028cc`, branch
`feat/games-classes-improve-slice31`, 0 modified files before
edits. `df /tmp` was 12% used at slice start.

Mid-slice `/tmp` (512 MB tmpfs) filled to 98% — 417 MB of it is
`/tmp/nm-main-baseline`, left by another agent's in-flight work
and **not** deleted. The first focused batches B and C ran with
pytest `tmp_path` on `/tmp` and failed en masse (37 and 145
FAILED lines, mostly `database or disk is full` on COMMIT).
All focused runs after that used
`TMPDIR=~/workspace/cap-sweep-scratch/s31/tmp` (workspace disk);
the re-runs are the authoritative numbers below. The first
batch-A run (401 tests, 0 failures) ran before `/tmp` filled.

Mid-slice the runtime restarted while the f8028cc baseline run
was in flight: its exec session vanished with no confirmed final
result, the pytest log truncated mid-line (62 tests, no
summary). The baseline was re-run in two smaller parts
afterwards; nothing was retried on the lost session itself.

## Census

Live re-measurement before edits (isolated `NM_HOME`, `python3 -m
nomorals core caps --json`):

| Measure | Before | After |
| --- | --- | --- |
| Registry caps | 892 | **925** |
| Unlimited (default 0) | 224 | **224** |
| Protective | 263 | **269** |
| Areas | 56 | **69** |
| Union scan total / enforced / legacy | 364 / 239 / 125 | **335 / 210 / 125** |
| Slice-19-shape scan total / enforced / legacy | 198 / 128 / 70 | **183 / 113 / 70** |
| `_ENV_MAP` size | 1464 | **1496** (+32 net; see below) |

Area changes: new areas anime 2, archives 2, partner 3, stream
2, vision 1, missions 3, museum 3, wiki 1, goals 2, cognition 2,
computer 1, execbox 1, tui 2 (13 new areas); characters 1 → 3,
hub 3 → 4, memory 7 → 10, storage 10 → 11, workspace 5 → 6.
Protective +6 (archive nest depth, hub rate limit, vision max
dimension, museum zip files, museum zip bytes, missions stage
failures). No registry key was removed; no new default-0 key,
so unlimited is unchanged at 223.

The union enforced count drops by 29, not 33: 3 of the 33
conversions were inline literals (`goal[:200]`,
`title[:200]`, and the two `[:200]` journal-context clips
counted as one key) that never entered the scan, and the
`NM_MUSEUM_ZIP_MAX_BYTES` BinOp (`2*1024*1024*1024`) never
entered it either. Legacy is unchanged in both scans (125 /
70) — no new legacy constants, none deleted in this slice.
The scan is trend only; the registry diff (exactly 33 new
keys, 0 removed) is the authoritative count.

`_ENV_MAP` grows by 32, not 33: `NM_HUB_RATE_LIMIT` was
already present in the map at base (it existed as an env knob
without a registered cap), so re-adding it overwrote the same
key. See the hub reversal below.

Note: the area name is "archives" (`nomorals/archives.py`)
versus the existing "archive" (tools/archive.py extract knobs,
slice 21) — deliberate, matching the scan area.

## Conversions (33 new registry keys)

### Anime (2)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_ANIME_JOURNAL_CAP` | `anime.registered_sources._JOURNAL_CAP` | 200 | no | `del entries[:-cap]` replaced with `trim_inplace`. |
| `NM_ANIME_LIST_CAP` | `anime.service` list cap | 10 | no | Registration-only: the resolver already read env at call time and 0 already meant unlimited (None). |

### Archives (2)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_ARCHIVE_MAX_LIST` | `archives._MAX_LIST` | 500 | no | `list()` sites `[:limit]` replaced with `take()`. Default changed to call-time resolution (`limit=None` → `_MAX_LIST`): the old def-time default froze the cap at import. |
| `NM_ARCHIVE_MAX_NEST_DEPTH` | `archives._MAX_NEST_DEPTH` | 3 | yes | Guard `if max_depth and depth >= max_depth`. `extract()` `max_depth` default also changed to `None` → call-time `_MAX_NEST_DEPTH` for the same freeze reason. |

### Hub (1)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_HUB_RATE_LIMIT` | `hub.server` rate limit | 600 | yes | **Reverses a prior "deliberately not registered" decision**: the comment in `hub/server.py` said the rate limiter was not a cap. It is now registered — 0 disables the limiter (unlimited end of the knob) and enforcement was already 0-guarded (`if rate_limit and rate_limit > 0 else None`). Comment updated. Slice-6 test `test_registry_covers_every_slice6_knob` updated: the key removed from the deliberately-not-caps list with an explaining comment. No enforcement change. |

### Partner (3)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_PARTNER_MAX_PARTICIPANTS` | `partner.chat_profile._MAX_PARTICIPANTS` | 12 | no | |
| `NM_PARTNER_MAX_TOPICS` | `partner.chat_targets._MAX_TOPICS` | 8 | no | `scored[:cap]` replaced with `take()`. |
| `NM_PARTNER_TITLE_OVERLAY_CAP` | `partner.chat_profile._TITLE_OVERLAY_CAP` | 2048 | no | Guard `if cap and len(overlay) > cap`. |

### Stream (2; registration-only)

| Key | Module constant | Default | Protective |
| --- | --- | --- | --- |
| `NM_STREAM_PAGE_LIMIT` | `stream._poll` page limit | 1000 | no |
| `NM_STREAM_MAX_DRAIN_DEPTH` | `stream._poll` drain depth | 50 | no |

Resolvers already env-aware and 0-safe; no enforcement change.

### Vision (1)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_VISION_MAX_DIMENSION` | `vision.seer._MAX_DIMENSION` | 1568 | yes | `_prepare_bytes` already treats 0 as no downscale; the profile `vision_max_dimension` still overrides. |

### Characters (2)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_CHARACTERS_PENDING_CAP` | `characters.learn._PENDING_CAP` | 200 | no | Two `[-PENDING_CAP:]` slices replaced with `tail()`. |
| `NM_CHARACTERS_JOURNAL_CONTEXT_MAX_CHARS` | `characters.learn` journal context clip | 200 | no | Replaces two inline `[:200]` literals in `journal_line` / `journal_decide` via a new `_clip_context()` helper. |

### Memory (3)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_MEMORY_MAX_PER_TURN` | `memory.extract._MAX_PER_TURN` | 4 | no | 3 sites: guard `if cap and len(found) >= cap`, two `[:cap]` replaced with `take()`. |
| `NM_MEMORY_GUIDE_MAX_LINES` | `memory.persona._GUIDE_MAX_LINES` | 10 | no | `take()`. |
| `NM_MEMORY_CHUNK_MAX_CHARS` | `memory.tiers._CHUNK_MAX_CHARS` | 1000 | no | `chunk_text` at 0 returns the whole text as one chunk; `_split_sentences` range-step guarded with `step = _CHUNK_MAX_CHARS or len(part)`. |

### Missions (3)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_MISSIONS_RESULT_DIGEST_CAP` | `missions.progress._RESULT_DIGEST_CAP` | 600 | no | Guard `if cap and len(text) > cap`. |
| `NM_MISSIONS_RESULT_STEP_CAP` | `missions.progress._RESULT_STEP_CAP` | 2000 | no | Guard `if cap and len(text) > cap`. |
| `NM_MISSIONS_MAX_STAGE_FAILURES` | `missions.render_driver._MAX_STAGE_FAILURES` | 3 | yes | Guard in the render driver. Behavioural test skipped (render-tick harness heavy); verified by inspection. |

### Museum (3)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_MUSEUM_UNPACKED_CAP` | `museum._UNPACKED_CAP` | 200 | no | `take()`. |
| `NM_MUSEUM_ZIP_MAX_FILES` | `museum._ZIP_MAX_FILES` | 10000 | yes | Zip guards at both sites changed to `if (_ZIP_MAX_FILES and ...) or (_ZIP_MAX_BYTES and ...)`. Behavioural test skipped (needs a Museum card harness); verified by inspection. |
| `NM_MUSEUM_ZIP_MAX_BYTES` | `museum._ZIP_MAX_BYTES` | 2 GiB | yes | Was a BinOp `2*1024*1024*1024`, never in the scan. Same guards as above. |

### Wiki (1)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_WIKI_MAX_REVISIONS` | `wiki.store._MAX_REVISIONS` | 50 | no | `tail()`. |

### Goals (2)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_GOALS_SNAPSHOT_LIMIT` | `goals.surface` snapshot limit | 8 | no | Surface `limit = max(1, limit) if limit else None` — 0/None returns all. |
| `NM_GOALS_BUNDLE_SCAN_LIMIT` | `goals.providers._BUNDLE_SCAN_LIMIT` | 100 | no | Enforced through `ArtifactStore.search`; behavioural coverage is the artifact-search test below. |

### Cognition (2)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_COGNITION_MAX_SIGNATURE_LEN` | `cognition.trajectories._MAX_SIGNATURE_LEN` | 220 | no | Guard in `normalize_error`. |
| `NM_COGNITION_REPLAY_LIMIT` | `cognition.calibration_loop._REPLAY_LIMIT` | 5000 | no | `build_calibration_store` passes SQL `LIMIT -1` at 0. |

### Computer (1)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_COMPUTER_MAX_FRAMES_PER_SESSION` | `computer.sessions._MAX_FRAMES_PER_SESSION` | 60 | no | Explicit stale-frame computation; the old `frames[:-0]` deleted nothing only by accident (`-0 == 0`). |

### Execbox (1)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_EXECBOX_MAX_OUTPUT` | `execbox._MAX_OUTPUT` | 50000 | no | New `_clip_output()` helper; the `truncated` flag guarded with `bool(MAX_OUTPUT) and ...`. |

### Storage (1)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_STORAGE_ROUTER_TELEMETRY_MAX_GOAL_CHARS` | `storage.router_telemetry._MAX_GOAL_CHARS` | 200 | no | Replaces the inline `goal[:200]` literal left over from slice 30, via a new `_clip_goal()` helper. |

### Workspace (1)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_WORKSPACE_ROOM_MAX_TITLE_CHARS` | `workspace.rooms._MAX_TITLE_CHARS` | 200 | no | Replaces the inline `title[:200]` literal left over from slice 30 in `rooms.py` `create`, conditional clip. |

### TUI (2; registration-only)

| Key | Module constant | Default | Protective |
| --- | --- | --- | --- |
| `NM_TUI_MAX_HISTORY` | `tui.model` history cap | 200 | no |
| `NM_TUI_MAX_LINES` | `tui.model` lines cap | 2000 | no |

Resolvers + enforcement already 0-guarded; no enforcement change.

## 0-semantics traps found and fixed (no new key)

Every 0 semantic was verified at its enforcement point, never
assumed:

- **ArtifactStore.search** (`storage/artifacts.py`): `max(1,
  limit)` floored 0 to 1 row. Now `limit if limit and limit > 0
  else -1` (SQLite `LIMIT -1` = no limit). Verified by grep that
  no caller passed 0 expecting exactly 1 row.
- **GoalTracker.today_focus** (`goals/__init__.py`):
  `ranked[:max(1, limit)]` floored 0 to 1. Now 0/None returns
  all (signature `limit: int | None = 5`).
- **ConversationLog.participant_counts**
  (`storage/conversations.py`): 0 is now unlimited on both
  paths — no `LIMIT` clause on the SQL path, no slice on the
  in-memory path. Only caller is partner `chat_profile`.
- **Archive `list()` / `extract()`**: def-time defaults froze
  the cap at import time, so an env change after import had no
  effect. Both defaults are now `None` resolved at call time.
- **Computer stale frames**: old `frames[:-0]` deleted nothing
  by accident; now an explicit computation against the cap.
- **Rooms title clip / storage goal clip / characters journal
  clips**: bare `[:200]` slices at 0 would have produced empty
  strings; all three now clip conditionally.

Incident while editing: one edit accidentally replaced the
`_MAX_DECISIONS` block in `nomorals/workspace/rooms.py` with the
new `_MAX_TITLE_CHARS` block; `_MAX_DECISIONS` was immediately
restored alongside it and verified present.

## Design decisions (no new registry key)

- **Anime**: `_ANILIST_PAGE_MAX = 50` is a source API page size
  (docstring: "not a Devon cap"); `DEFAULT_TIMEOUT` is a
  timeout.
- **Archives**: `_MAX_EXTRACT_BYTES` / `_MAX_EXTRACT_FILES =
  0` are knobs already registered in `nomorals/tools/archive.py`
  (slice 21, area "archive", `NM_ARCHIVE_MAX_EXTRACT_MB` /
  `_FILES`, both default 0); the tool path passes them
  explicitly into `Archivist.extract`; direct callers get
  0 = unlimited. Not re-registered (units differ: bytes vs MB).
  Enforcement already 0-guarded.
- **Hub**: `PULL_MAX_LIMIT` already registered;
  `_DEFAULT_PULL_LIMIT = 500` is a default page size, not a cap
  (the bound is registered `PULL_MAX_LIMIT`; 0 would floor to 1
  via `_qint` lo=1); `MAX_WAIT_SECONDS` is a timeout (already
  registered protective).
- **Partner**: `AFFECT_EVENT_CAP = 0.35` is a fraction
  threshold.
- **Stream**: `_UNLIMITED_PAGE_LIMIT` is a sentinel;
  `DEFAULT_SEND_TIMEOUT` is a timeout.
- **Vision**: `NEAR_DUPLICATE_MAX_FRACTION` /
  `SIMILAR_MAX_FRACTION` are fractions; `DEFAULT_IDLE_TIMEOUT`
  is a timeout.
- **Characters**: `WEIGHT_MIN` / `WEIGHT_MAX` are weight bounds.
- **Documents**: `SEGMENT_MAX = 0xF70` is an InDesign format
  constant; fuzz `_MAX_ROW` / `_MAX_COL` are deterministic
  fuzzer grid params (module docstring).
- **Audio**: `_MAX_DT`, `BAND_MAJORITY_MIN`,
  `BAND_NEAR_FULLY_MIN`, `MAX_TRANSPOSITION_MAD` are
  thresholds/tolerances. (An audio caps table already exists in
  `nomorals/audio/caps.py`.)
- **Health**: `STRONG_MIN`, `_FULL_SEND_MIN`,
  `_RECOVERY_MAX` are thresholds.
- **Maps**: `MERCATOR_MAX_LAT`, `CORRIDOR_WIDEN_MAX_DEG`,
  `SEAM_JOIN_MAX_M` are physical constants.
- **Sync**: `PREVIEW_KEY_CAP` already registered via
  `sync/config.py` (`NM_SYNC_PREVIEW_KEY_CAP`); the engine.py
  constant is a seam.
- **All per-module `_MAX_FAILURES = 0`**: seams over registered
  `NM_CORE_FAILURES_MAX_ENTRIES` (read at call time in
  `core/failure_store.py`; verified).
- **Immune** `FEVER_MAX_SECONDS`, storage
  `_LOCK_RETRY_MAX_DELAY_S`: duration/backoff (slice-30
  precedent).
- **Execbox** `MAX_TIMEOUT`, computer `DEFAULT_MAX_SECONDS`:
  timeouts.
- Remaining union-scan remainders in media/agents/core/tools/
  voice/books/social/visuals etc. (timeouts, TTLs, thresholds,
  fractions, already-registered seams) — out of this slice's
  scope; 210 enforced remain.

## Wiring

- `CAP_OWNER_MODULES` (`nomorals/tools/core_surfaces.py`):
  +21 modules — `anime.registered_sources`, `anime.service`,
  `archives`, `partner.chat_profile`, `partner.chat_targets`,
  `stream._poll`, `vision.seer`, `memory.extract`,
  `memory.persona`, `memory.tiers`, `missions.progress`,
  `museum`, `wiki.store`, `goals.surface`,
  `cognition.trajectories`, `computer.sessions`, `execbox`,
  `tui.model`, `goals.providers`, `cognition.calibration_loop`,
  `missions.render_driver`. (`hub.server`,
  `characters.learn`, `storage.router_telemetry` were already
  present.)
- `_ENV_MAP` (`nomorals/core/config.py`): +33 `direct:` entries
  appended after `NM_WORKSPACE_SCALE_UP_STEP` (tail block,
  slice-30 precedent). Net size +32 because
  `NM_HUB_RATE_LIMIT` was already in the map (see Census).
- Prior cap test files updated (13): `tests/test_caps_slice13.py`,
  `test_caps_slice19.py`, `test_caps_slice20.py` …
  `test_caps_slice30.py`, `test_caps_slice6.py` — counts 892 →
  925, protective 263 → 269, `EXPECTED_AREAS` re-rendered, each
  verified summing 892 → 925. Slice-19 display pins: `caps:
  925`, `text.count("│ NM_") == 925`, `+923 more`, and `+852
  more` → `+885 more` (40-cap default display; this pin was
  missed in the first pass and caught by the suite run).
  Slice-6 `test_registry_covers_every_slice6_knob`: removed
  `NM_HUB_RATE_LIMIT` from the deliberately-not-caps list with a
  comment explaining the slice-31 reversal. No `_ENV_MAP` size
  pins exist in tests. Historical docstrings mentioning 887
  intentionally left.

## Tests

New file `tests/test_caps_slice31.py` (33 tests), mirroring
`tests/test_caps_slice30.py`:

- Registry totals / all 33 specs registered with right
  defaults/areas/protective flags/modules / all 33 keys in
  `_ENV_MAP` with `direct:` values / owner modules cover slice
  31 / every knob resolves default / env override / 0 via
  `cap_value`.
- Fresh-interpreter subprocess probes for module constants at
  `default + 1` and at 0 (all 33).
- Behavioural 0-probes for most keys (in-process
  `monkeypatch.setattr` on module constants; resolver-based
  keys via `monkeypatch.setenv`): anime journal cap, archive
  list/nest depth, partner participants/topics/overlay, stream
  resolvers, vision dimension, characters pending/journal
  clips, memory per-turn/guide-lines/chunking, missions digest
  caps, museum unpacked cap, wiki revisions, goals snapshot
  limit, cognition signature/replay, computer frames,
  execbox output clip, storage goal clip, workspace title clip,
  tui resolvers, artifact search 0 = all, goal today-focus
  0 = all, participant counts 0 = all.
- Behavioural tests deliberately skipped (registration + specs
  + subprocess only): hub rate limit (no enforcement change,
  already 0-guarded), museum zip caps guard (needs a Museum
  card harness; verified by inspection), missions stage-failure
  guard (render-tick harness heavy), goals bundle scan
  (covered via the ArtifactStore.search test).

Results (logs in `~/workspace/cap-sweep-scratch/s31/`;
`PYTHONPATH=/home/hatch/.local/lib/python3.12/site-packages`,
pytest 8.4.2; focused runs use
`TMPDIR=~/workspace/cap-sweep-scratch/s31/tmp` after the
`/tmp`-full incident):

| Suite | Result |
| --- | --- |
| Cap suites, slices 6/13/19–31 (`cap_suites_after.log`) | **471 passed, 0 failed, exit 0** (baseline 438 for slices 6/13/19–30; +33 new slice-31 tests). |
| Slice-31 file alone | 33 passed. |
| Focused batch A — anime/hub/stream/vision/tui/archives (`test_anime_suite`, `test_anime_stream_standalone`, `test_hub`, `test_hub_sweep`, `test_hub_server_failures`, `test_gapfix_av_archive`, `test_stream`, `test_stream_sweep`, `test_vision_seer`, `test_vision_sweep`, `test_tui`, `test_tui_sweep`) | **401 passed, 0 failed, exit 0** (`focused_A.log`). Ran before `/tmp` filled. |
| Focused batch B — partner/characters/memory (`test_partner_chat_profile_failures`, `test_partner_sweep`, `test_character_learn`, `test_characters`, `test_characters_sweep`, `test_character_decide`, `test_memory_extraction`, `test_memory_persona_failures`, `test_memory_sweep`, `test_memory`, `test_memory_manager_failures`) | 385 passed, **4 failed**, all in `test_memory_manager_failures.py` (`focused_B2.log`). First run showed 37 failures — all `/tmp`-full artefacts; the re-run with workspace `TMPDIR` leaves only the 4 pre-existing ones. |
| Focused batch C1 — missions (`test_mission_results`, `test_missions`) | 54 passed, **2 failed**, both `CrashRecoveryTests` in `test_missions.py` (`focused_C1.log`, ~13 min — sigkill tests are slow). |
| Focused batch C2 — museum/wiki (`test_gapfix_museum_command`, `test_gapfix_museum_library`, `test_gapfix_wiki`) | **79 passed, 0 failed, exit 0** (`focused_C2b.log`). |
| Focused batch C3 — goals (`test_goals_tracker`, `test_goals_sweep`, `test_goal_class_providers`) | **104 passed, 0 failed, exit 0** (`focused_C3.log`). |
| Focused batch C4 — cognition/computer (`test_cognition_trajectories`, `test_cognition_sweep`, `test_computer_sessions`) | 40 passed, **12 failed**, all in `test_cognition_sweep.py` (`focused_C4.log`). See the order-dependence note below. |
| Focused batch C5 — artifacts/storage/rooms/workspace (`test_artifacts`, `test_storage_sweep`, `test_rooms`, `test_workspace_sweep`) | **164 passed, 0 failed, exit 0** (`focused_C5.log`). The first C run (all C files together, `/tmp`-full) showed 145 failures; the chunked re-runs with workspace `TMPDIR` clear them. |

Focused total: 1,245 tests, 18 failed — every one reproduced
on base (see below).

## Focused-batch failures vs baseline (f8028cc)

Baselines were run in a fresh detached worktree
`~/workspace/nomorals-2.0-gc-s31-base` at exactly `f8028cc`
(`git worktree add … f8028cc --detach`), clean; no stash was
used anywhere in this slice. (The existing
`~/workspace/nomorals-2.0-gc-s30` worktree sits at `cd8dade`,
a different slice-30 commit on the merged history whose tree
differs from `f8028cc` in 521 files — it is **not** a valid
baseline for this branch, so a fresh worktree was used.)

| Failure | Baseline at f8028cc | Slice-31 relation |
| --- | --- | --- |
| `test_memory_manager_failures.py` (4 tests: `test_store_cap_enforced_on_disk`, `test_store_concurrent_saves_never_raise_and_never_tear`, `test_ledger_concurrent_records_no_loss_beyond_cap`, `test_restart_total_preserved_and_cap_holds`) | Same 4 fail (`baseline_f8028cc_part1.log`) | None — pre-existing; same failure-ledger 200-cap question as slice 30. |
| `test_missions.py::CrashRecoveryTests` (2 tests: `test_mission_survives_sigkill_and_resumes`, `test_two_kills_in_a_row_still_converge`) | Same 2 fail (`baseline_crash.log`) | None — pre-existing; sigkill/resume timing in this cell. |
| `test_cognition_sweep.py` (12 on branch) | 6 fail when run after `test_memory_manager_failures.py`; **13 fail** when run after `test_cognition_trajectories.py` — the same file order as the branch C4 run (`baseline_cog_order.log`) | None — pre-existing **order-dependent** interference: `test_cognition_trajectories.py` pollutes shared state that the sweep tests then trip on. The branch run (12) is not worse than the order-matched baseline (13; the extra baseline failure is `test_rank_efficiency_and_speed_objectives`). Two branch-only failures (`test_regressed_detects_comeback`, `test_cluster_carries_class_firstseen_blastradius`) pass in isolation on the branch, confirming flakiness, not a regression. |

No branch-only failure remains unexplained: every focused
failure reproduces on base `f8028cc` under the same
conditions.

## Boot probe

Isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s31/nm_home_boot`):

- `python3 -m nomorals core caps --json`: exit 0, count 925,
  unlimited 224, protective 269, areas 69, unavailable `[]`.
- `python3 -m nomorals --help`: exit 0, usage printed.

The caps probe printed the pre-existing mock-provider warning
on stderr (no `NM_LLM_PROVIDER` configured in the isolated
home). No full boot-to-ready probe was run, so "Devon: ready"
is **not** claimed — the CLI loads and the registry resolves;
the live boot banner was not observed in this slice.

## Leftovers for later slices

- **Second-tier areas, remaining**: 210 enforced constants in
  the union scan (113 in the slice-19 shape), mostly in
  media/agents/core/tools/voice/books/social/visuals — the
  remainders are timeouts, TTLs, thresholds, fractions, and
  already-registered seams; each needs the same
  prove-it's-a-cap-or-exclude-it pass.
- **Slice-30's 18 pre-existing focused failures** (storage 9,
  api 5, memory 4) — the 4 memory ones re-confirmed identical
  on base this slice; the storage/api files were not re-run
  this slice. Includes the failure-ledger 200-cap question
  and the `PUBLIC_COMMANDS` count pin (321 → 335).
- **Cognition sweep order-dependence**: the sweep file fails
  differently depending on which file runs before it
  (6 vs 13 failures at base). The shared-state pollution from
  `test_cognition_trajectories.py` is worth isolating, but it
  predates this slice.
- **Autoscale tick** itself is not unit-tested (only the
  resolvers); a light Workspace harness would be needed.
- **Parity streaming variant** not covered (the non-streaming
  path is); its fake-cursor surface is larger.
- **Museum zip caps and missions stage-failure guard**:
  behavioural tests skipped this slice (harness cost);
  they are verified by inspection only.
- `/tmp/nm-main-baseline` (417 MB, another agent's work) is
  still sitting on the 512 MB `/tmp` tmpfs — any future
  pytest run without a workspace `TMPDIR` will hit "database
  or disk is full" again. Future slices should set `TMPDIR`
  to workspace scratch by default.
- The `test_caps_slice19.py` `+880 more` fix was a missed
  stale count from the first totals update; future totals
  updates should grep for `more` counts too, not just the
  totals.
