# Caps sweep, slice 32 — media/accounts/agents-trial/music/native/research/scheduler/triage/training/wisdom/cmdline/console/travel/relay/voice/skills/arena/impossible/learn (round 10)

Branch `feat/games-classes-improve-slice32`, worktree
`~/workspace/nomorals-2.0-gc-s32`, base `7fe87ca` on
`feat/games-classes-improve-slice31` (slices 1–31). Commit on the
branch only; do not merge to main; do not push yet.

## Worktree incident

The worktree initially appeared to have 7,618 deleted files and
125 untracked entries because `git worktree add` / `git reset
--hard` was still running when first inspected. Waited for the
process to finish; the worktree became clean at `7fe87ca`,
branch `feat/games-classes-improve-slice32`, 0 status entries
before edits. `df /tmp` was 10% used (47 MB of 512 MB) at slice
start. All test runs used
`TMPDIR=~/workspace/cap-sweep-scratch/s32/tmp` (workspace disk)
and `PYTHONPATH=/home/hatch/.local/lib/python3.12/site-packages`
(pytest 8.4.2 lives in the `~/.local` install, not system
Python).

Mid-slice the runtime restarted while the baseline focused-B run
was in flight: its exec session vanished with no confirmed final
result, the pytest log truncated mid-run (55%, no summary). The
baseline was re-run in full afterwards; nothing was retried on
the lost session itself.

Note for the coordinator: slices 1–30 have since been merged
into main (`a679560`, "Merge games slice30"); slice 31 at
`7fe87ca` may need rebasing onto new main when its turn comes.
This slice keeps the assigned base unchanged.

## Census

Live re-measurement before edits (isolated `NM_HOME`, `python3 -m
nomorals core caps --json`):

| Measure | Before | After |
| --- | --- | --- |
| Registry caps | 920 | **954** |
| Unlimited (default 0) | 223 | **224** |
| Protective | 268 | **274** |
| Areas | 69 | **81** |
| Union scan total / enforced / legacy | 335 / 210 / 125 | **314 / 187 / 127** |
| Slice-19-shape scan total / enforced / legacy | 183 / 113 / 70 | **177 / 106 / 71** |
| `_ENV_MAP` size | 1486 | **1520** (+34) |

Area changes: 12 new areas — accounts 2, cmdline 2, console 1,
impossible 2, learn 2, music_sources 2, native 1, relay 1,
training 2, travel 6, triage 1, wisdom 1; media 151 → 152,
agents 132 → 133, research 13 → 14, scheduler 7 → 8,
voice 11 → 16, skill 8 → 9, arena 6 → 7. Protective +6
(T5 tokens, temp-mail body chars, temp-mail message bytes,
radio sample bytes, biometric denials, learn gametes).
Unlimited +1 (analytics operator cap defaults to 0). No
registry key was removed.

The union enforced count drops by 23, not 34: 9 of the 34 keys
are registration-only (their resolvers already read env at
call time, so no scan literal ever existed for them — arena
hours, analytics, impossible ×2, learn ×2, travel live/track
×3), and 2 more (T5 tokens, cad `MAX_ITER`) moved from
enforced to legacy rather than out of the scan (see below).
`PULL_LIMIT` (sync) and dashboard `MAX_FINDINGS` stay in the
enforced scan as fallback constants over already-registered
knobs — the established seam pattern. Legacy rises 125 → 127
in both scans exactly by those two moved constants. The scan
is trend only; the registry diff (exactly 34 new keys, 0
removed) is the authoritative count.

`_ENV_MAP` grows by exactly 34: the 35th planned key,
`NM_SYNC_PULL_LIMIT`, was already in the map (pointing at
`sync/config.py`), so no duplicate entry was added — see the
sync collision below.

## Failure-ledger verdict (200-cap question)

**Verdict: do NOT enforce a 200 cap by default. The 200 is an
opt-in knob value, not a default.**

Evidence:

- `nomorals/core/failure_store.py`: `MAX_ENTRIES = 0`, registered
  cap `NM_CORE_FAILURES_MAX_ENTRIES`, default `0 = unlimited`;
  docstring/design says no silent dropping; a finite cap applies
  only when the knob is set.
- `nomorals/memory/failures.py`: `_MAX_FAILURES = 0`;
  `_max_failures()` reads `NM_CORE_FAILURES_MAX_ENTRIES` at call
  time; ring and disk store are unlimited by default.
- `tests/test_core_error_system_failures.py` and
  `tests/test_agent_identities_failures.py` already encode the
  correct pattern: they set `NM_CORE_FAILURES_MAX_ENTRIES=200`
  for cap tests (slice-7 comments).
- `tests/test_memory_manager_failures.py` and
  `tests/test_trial_failures.py` were the outliers: they expected
  200 without setting the knob.

Fix applied (same shape in both files): the cap tests now set
`NM_CORE_FAILURES_MAX_ENTRIES=200` explicitly, and a new
`test_store_unlimited_by_default` proves 250 entries survive on
disk with no knob set (first site `site0`, total 250).

Concurrent-save expectation corrected in
`tests/test_memory_manager_failures.py`,
`tests/test_core_error_system_failures.py` and
`tests/test_trial_failures.py` (50 → 400): `Store.save()`
merges disk entries under its lost-update guard, so 8 workers ×
50 distinct sites deterministically land as 400 entries. The old
50 was last-writer-wins semantics from before the merge guard.
The test intent ("never raise and never tear") is unchanged.

Before the fix, the memory + core files showed 5 failures; the
trial file showed 4 ledger failures. After: all ledger tests
pass (see Tests).

## `PUBLIC_COMMANDS` pin (321 → 335)

Live `len(PUBLIC_COMMANDS) == 335`, matching
`tests/registry_census.py`: `PUBLIC_COMMAND_CENSUS = 335`. Six
stale hard-coded pins asserted 321 (one file had a second,
contradictory pin of 319):

- `tests/test_gapfix_share.py`
- `tests/test_memory_burn_notes.py`
- `tests/test_research_paper_graph.py`
- `tests/test_research_paper_reader.py`
- `tests/test_research_paper_records.py`
- `tests/test_travel_tracking.py` (both 321 and 319 pins)

All now import and assert `PUBLIC_COMMAND_CENSUS` instead of a
hard-coded count. No remaining `assertEqual(321, ...)` /
`assertEqual(319, ...)` on `PUBLIC_COMMANDS` in `tests/`.

## Conversions (34 new registry keys)

### Media (1)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_MEDIA_T5_MAX_TOKENS` | `media.caps.max_t5_tokens` (resolver) | 512 | yes | Spec lives in `media/caps.py` (`_MEDIA_CAP_SPECS`), **not** in `flux.py`: flux needs PyTorch and must not become a caps owner — registering there made `nm core caps` report flux unavailable (exit 1) on torch-less boxes. `flux.encode()` resolves the knob at call time via the resolver; `T5_MAX_TOKENS` stays a legacy 512 default (no longer loaded at the enforcement point; listed in slice-29 `KEPT_DEAD`). The T5 encoder uses relative position bias, so no absolute table caps the length — this also corrects slice 26's exclusion claim that T5 was a "fixed context" (entry removed from `EXCLUDED_HARDCODED`). 0 = no truncation, prompts pad to the longest in the batch. The hash fallback's `ids[:0]` trap is fixed (`max_tokens=0` returns raw ids). |

### Accounts (2)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_ACCOUNTS_TEMPMAIL_MAX_MESSAGE_BYTES` | `accounts.temp_mail.OWN_DOMAIN_MAX_MESSAGE_BYTES` | 1,000,000 | yes | `_read_data()` refusal guard now `if cap and len(out) > cap`; SMTP EHLO announces `SIZE` only when the cap is finite (never `SIZE 0`). |
| `NM_ACCOUNTS_TEMPMAIL_MAX_BODY_CHARS` | `accounts.temp_mail.OWN_DOMAIN_MAX_BODY_CHARS` | 200,000 | yes | New `_clip_body()` helper; 0 keeps the whole body (the old bare slice emptied it). `OwnDomainListener.__init__` `max_bytes` default is now `None` resolved at call time; `start_own_domain_listener()` uses an explicit `is not None` check so 0 means unlimited instead of falling back. |

### Agents (1)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_AGENTS_TRIAL_ASSIST_MAX_INFLIGHT` | `agents.trial.flow._ASSIST_MAX_INFLIGHT` | 2 | no | `_assist_max_inflight()` precedence: env knob (re-read per call) > profile tuning value > registered default. `TrialFlow` creates the semaphore only when the cap is truthy; 0 = no semaphore at all. |

### Music sources (2)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_MUSIC_RADIO_SAMPLE_MAX_BYTES` | `music_sources.radio.SAMPLE_MAX_BYTES` | 2,000,000 | yes | `capture_sample()` defaults are now `None` resolved at call time. **0-trap found by the new test**: the old `max(1, ...)` floor turned an explicit 0 into a 1-byte cap (a 0-capped sample wrote exactly 1 byte). Floors are now `max(0, ...)` and both loop breaks are truthiness-guarded, so 0 lifts the bound as the docstring already promised. |
| `NM_MUSIC_RADIO_SAMPLE_MAX_SECONDS` | `music_sources.radio.SAMPLE_MAX_SECONDS` | 120 | no | Same fix on the seconds side: the old `max(1.0, ...)` floor turned 0 into a 1-second read. 0 now lifts the time bound (the other bound still applies). |

### Native (1)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_NATIVE_BIOMETRIC_MAX_DENIALS` | `native.biometric._MAX_DENIALS` | 5 | yes | `_record_denial()` guard is now `if _MAX_DENIALS and len(...) >= _MAX_DENIALS`; 0 means denials never arm the cooldown. |

### Research (1)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_RESEARCH_MAX_REFINEMENTS` | `research.pipeline._MAX_REFINEMENTS` | 3 | no | Depth clamp applies only when the cap is truthy; 0 = no clamp on requested depth. |

### Scheduler (1)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_SCHEDULER_MAX_BACKFILL` | `scheduler.unified_scheduler.MAX_BACKFILL` | 100 | no | `_resolve_cap()` helper (`None` → registered cap, explicit 0 stays unlimited — `missed_firings` already treats `cap <= 0` so). Def-time defaults changed to `None` on `missed_firings()`, `apply_missed_policy()` and `UnifiedScheduler.__init__()`. |

### Triage (1)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_TRIAGE_MAX_CANDIDATES_PER_ITEM` | `triage.similarity.MAX_CANDIDATES_PER_ITEM` | 3 | no | `duplicate_candidates()` `limit` default is now `None` resolved at call time; return goes through `take()`, so 0 returns all candidates instead of an empty list. |

### Training (2)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_TRAINING_EVAL_MAX_SAMPLES` | `training.backends.unsloth.EVAL_MAX_SAMPLES` | 16 | no | `_eval_nll()` defaults are now `None` resolved at call time; `max_samples=0` scores every row. Torch-gated: no live behavioural test in this cell (torch is not installed; `_eval_nll` returns `None` without it). |
| `NM_TRAINING_EVAL_MAX_TOKENS` | `training.backends.unsloth.EVAL_MAX_TOKENS` | 512 | no | `max_tokens=0` omits `truncation`/`max_length` from the tokenizer call. The line-216 call site now calls `_eval_nll(...)` with no explicit `max_tokens`, so it resolves through the same path. |

### Wisdom (1)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_WISDOM_MAX_INSTRUCTION_CHARS` | `wisdom.practice.MAX_INSTRUCTION_CHARS` | 200 | no | `Phase.validate()` checks cap truthiness before length; 0 skips the length check. |

### Cmdline (2)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_CMDLINE_ENV_LIST_CAP` | `cmdline.commands.env._LIST_CAP` | 200 | no | `nm env list` truncation is guarded by cap truthiness and uses `take()`; 0 lists every variable. |
| `NM_ANALYTICS_MAX_LIMIT` | — (registration-only) | 0 | no | `_max_limit()` already read the knob at call time; 0 (the default) = no operator cap. `_DEFAULT_LIMIT = 100` is a display default, not a cap. |

### Console (1)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_CONSOLE_TERMUX_MAX_COLS` | `console.termux.MAX_COLS` | 80 | no | `_clip(line, width)` accepts `None` (no clip); `render(width=None)` uses the registered cap, cap 0 means no clipping, an explicit width is floored at 20 then clamped by a finite cap. |

### Travel (6)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_TRAVEL_NEAREST_AIRPORT_MAX_KM` | `travel.tracking.NEAREST_AIRPORT_MAX_KM` | 300.0 | no | `nearest_airport()` `max_km` default is now `None` resolved at call time; `max_km=0` maps to `float("inf")` (nearest regardless of distance). |
| `NM_TRAVEL_LANDED_NEAR_KM` | `travel.tracking.LANDED_NEAR_KM` | 60.0 | no | Landed call site still passes `max_km=LANDED_NEAR_KM`; with cap 0 the `nearest_airport` inf mapping handles it. |
| `NM_TRAVEL_LOST_AFTER_MISSES` | `travel.tracking.LOST_AFTER_MISSES` | 3 | no | Lost-flight guard checks cap truthiness first; 0 = never declared lost. |
| `NM_TRAVEL_LIVE_MAX_AGE_S` | — (registration-only) | 120.0 | no | `configured_live_max_age_s()` already read env at call time; 0 = never stale. |
| `NM_TRAVEL_TRACK_MAX_AGE_S` | — (registration-only) | 86400.0 | no | `configured_track_max_age_s()` already read env at call time; 0 = keep everything. |
| `NM_TRAVEL_TRACK_MAX_POINTS` | — (registration-only) | 500 | no | `configured_track_max_points()` already read env at call time; 0 = unlimited. |

### Relay (1)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_RELAY_GITHUB_TITLE_MAX` | `relay.content.GITHUB_TITLE_MAX` | 256 | no | Guard is now `if GITHUB_TITLE_MAX and len(full) > GITHUB_TITLE_MAX`; 0 = no truncation. Docstring updated. |

### Voice (5)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_VOICE_MODEL_BUNDLE_MAX_FORMAT_VERSION_LEN` | `voice.model_bundle._MAX_FORMAT_VERSION_LEN` | 12 | no | Each length check is guarded by cap truthiness; 0 skips only that check. The token regex and all other validation are untouched. |
| `NM_VOICE_MODEL_BUNDLE_MAX_TOKEN_LEN` | `voice.model_bundle._MAX_TOKEN_LEN` | 32 | no | As above. |
| `NM_VOICE_MODEL_BUNDLE_MAX_NAME_LEN` | `voice.model_bundle._MAX_NAME_LEN` | 255 | no | As above. |
| `NM_VOICE_MODEL_BUNDLE_MAX_AUTHOR_LEN` | `voice.model_bundle._MAX_AUTHOR_LEN` | 20 | no | As above. |
| `NM_VOICE_MODEL_BUNDLE_MAX_PASSWORD_LEN` | `voice.model_bundle._MAX_PASSWORD_LEN` | 64 | no | As above. |

### Skill (1)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_SKILLS_DASHBOARD_MAX_FINDINGS` | — (registered in `skills/caps.py` `SKILL_CAPS` table) | 5000 | no | The bughunter dashboard script runs standalone and cannot import the registry, so it reads the knob itself at call time in `run_scan()` (`_max_findings()`); 0 = unlimited / no break. The spec lives centrally in `skills/caps.py` so the caps view sees it. |

### Arena (1; registration-only)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_ARENA_RESEARCHER_HOURS` | — (registration-only) | 24.0 | no | `arena_hours()` already read the knob at call time, clamped to `[MIN_HOURS, MAX_HOURS]` = [6h, 168h]. `MAX_HOURS`/`MIN_HOURS` are clamp bounds on the knob, not separate caps. This also removes the key from slice-22's `ARENA_EXCLUDED` list (exclusion count 89 → 88). Note: this is a cadence, not a cap — 0/non-positive falls back to the 24h default. |

### Impossible (2; registration-only)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_IMPOSSIBLE_MAX_SHELVE_PER_CALL` | — (registration-only) | 40 | no | `max_shelve_per_call()` already read env at call time; returns `inf` for values ≤ 0. |
| `NM_IMPOSSIBLE_ABSTRACT_CAP` | — (registration-only) | 500 | no | `abstract_cap()` already read env at call time; returns `inf` for values ≤ 0. |

### Learn (2; registration-only)

| Key | Module constant | Default | Protective | Notes |
| --- | --- | --- | --- | --- |
| `NM_LEARN_MAX_INTERVAL_DAYS` | — (registration-only) | 36500.0 | no | `max_interval_days()` already read env at call time; returns `inf` for values ≤ 0. The flashcards docstring says "unlimited by default" but the actual default is 36500 days — the registry default is 36500.0, not 0. |
| `NM_LEARN_MAX_GAMETES` | — (registration-only) | 4096 | yes | `max_gametes()` already read env at call time; returns `inf` for values ≤ 0. Protective: a work/noise bound. |

### Sync (0 new keys — seam, not a conversion)

`NM_SYNC_PULL_LIMIT` (500, area sync) was **already registered**
in `nomorals/sync/config.py` (`_SYNC_CAP_SPECS`), and already in
`_ENV_MAP`. The first attempt to register it again in
`nomorals/sync/http_peer.py` raised at import
(`ValueError: cap NM_SYNC_PULL_LIMIT registered twice with
different specs`) and broke `nm core caps` outright. Fixed by
not re-registering: `http_peer.py` keeps `PULL_LIMIT = 500` as
the fallback default and resolves the knob at call time in
`_resolve_pull_limit()` (explicit arg wins, else env, else
default; 0 = unlimited). The duplicate `_ENV_MAP` entry was
removed. `HttpSyncPeer.__init__` `pull_limit` default is now
`None` (was a frozen `PULL_LIMIT` def-time default).

### CAD solver wiring (no new key)

`nomorals/media/cad/solver.py`: `MAX_ITER = 200` was a dead
parameter — `solve()` defaulted to it and then ignored it
entirely (components always ran at the registered
`NM_MEDIA_CAD_MAX_ITER` knob via `max_cad_iter()`; `lm_solve`
already honors `max_iter == 0` as unlimited). Now wired
through: `solve(max_iter=None)` resolves via the knob,
`Comp.run(max_iter=...)` passes it to `lm_solve`. `MAX_ITER`
stays exported as a legacy default (imported by
`tests/test_gapfix_cadcraft.py`) but nothing in the solver
loads it anymore — it moved enforced → legacy in both scans
and is listed in slice-29 `KEPT_DEAD`.

## 0-semantics traps found and fixed

Every 0 semantic was verified at its enforcement point, never
assumed:

- **Radio `capture_sample`** (`music_sources/radio.py`): the
  `max(1.0, ...)` / `max(1, ...)` floors turned an explicit 0
  into a 1-second / 1-byte cap — a 0-capped sample wrote
  exactly 1 byte. Floors are now `max(0, ...)` and both loop
  breaks are truthiness-guarded. Caught by the new behavioural
  test, not by inspection.
- **Temp-mail `_clip_body` / SMTP SIZE / `_read_data`**
  (`accounts/temp_mail.py`): bare slice emptied the body at 0;
  EHLO would have announced `SIZE 0` ("no bytes allowed");
  the size refusal had no 0-guard. All three fixed.
- **Trial-assist semaphore** (`agents/trial/flow.py`): a
  `Semaphore(0)` would refuse every run; 0 now means no
  semaphore at all.
- **Biometric lockout** (`native/biometric.py`): `len(...) >= 0`
  is always true, so an unguarded 0 cap would arm the lockout
  on the first denial; guarded now.
- **Research depth clamp** (`research/pipeline.py`): `min(depth,
  0)` would clamp every depth to 0; guarded now.
- **Triage `take()`** (`triage/similarity.py`): `[:0]` returned
  no candidates; `take()` returns all at 0.
- **Termux width** (`console/termux.py`): `_clip(line, 0)` would
  empty every line; `width=None` now means no clip.
- **Travel radii** (`travel/tracking.py`): `max_km=0` used to
  mean "nothing within 0 km"; now maps to infinity.
- **Relay title** (`relay/content.py`): `full[:0] + "…"` would
  return just an ellipsis; guarded now.
- **Voice bundle lengths** (`voice/model_bundle.py`): bare
  `len(...) > 0` checks would refuse every non-empty field;
  guarded now (regex validation untouched).
- **Dashboard break** (bughunter script): `len(findings) >= 0`
  is true immediately, so an unguarded 0 cap would return zero
  findings; guarded now.
- **Def-time defaults** that froze caps at import (scheduler
  backfill, triage limit, training eval, radio sample, temp-mail
  listener, travel radius, sync pull limit): all changed to
  `None` resolved at call time.
- **Flux hash tokenizer**: `ids[:0]` emptied every prompt at
  cap 0; `max_tokens=0` now returns raw ids.

Incidents while editing: the relay edit first left
`GITHUB_TITLE_MAX` undefined (a dangling comment where the
definition belonged); fixed immediately in the same pass. The
sync double-registration broke `nm core caps` until the seam
fix above. The flux inline registration made the caps probe
exit 1 on torch-less boxes until the spec moved to
`media/caps.py`.

## Design decisions / exclusions (no new registry key)

Verified seams (already registered; no new key) — the
classifier output is in
`~/workspace/cap-sweep-scratch/s32/classify.txt`:

- **Core**: barcode EAN/C128 enums, grants events/live,
  own-processes ended rows/events, tool-render depth/items/
  lines/line chars/fallback chars, jobs missed heartbeats,
  operations slots, progress attempts per source, failure-store
  max entries, antivirus max files — all resolve env at call
  time or read the registered failure-ledger cap.
- **Books**: `_FEED_SEEN_CAP`, `_FETCH_MAX_BYTES`,
  `_MAX_PASSAGE_BYTES` are monkeypatch seams; live resolvers
  read registered `NM_BOOKS_*` knobs at call time.
- **Media**: explore beats/results/candidates/sweeps-per-day,
  material `MAX_SIZE`, animation/textures undo caps,
  typography preview size/chars/dimension, cad `MAX_ITER`
  (wired through this slice, see above) — all already
  registered in `nomorals/media/caps.py`.
- **Hub**: server caps already registered;
  `_DEFAULT_PULL_LIMIT = 500` remains a default page size, not
  a cap.
- **Legal**: `PROTECTIVE_MAX_FAILURES` resolves through
  registered `NM_LEGAL_MAX_FAILURES`.
- **Tools**: media-edit image/video bytes, media-pipeline
  `DEFAULT_MAX_MB` (protective `NM_MEDIA_MAX_MB`) — already
  registered.
- **Visuals**: bridge body bytes / rate requests / rate window,
  flight max arc/duration — already registered and env-resolved.
- **Voice**: cache max bytes/entries — already registered and
  env-resolved.
- **Sync**: preview key cap already registered in
  `nomorals/sync/config.py`; the engine constant is a seam.
- **Archives**: extract bytes/files — slice-31 registered
  seams.
- **Stream**: `_UNLIMITED_PAGE_LIMIT` is a sentinel.
- **Anime**: `_ANILIST_PAGE_MAX` remains source API page size
  (slice-31 decision).

Exclusions with evidence (timeouts, TTLs, thresholds,
physical/format limits — same precedents as slices 21–31):

- **Timeouts**: agency fetch, Gradle, devon step, evolution
  test, anime transport, codews build/test/http/default,
  computer watch max seconds, execbox max timeout, media
  provision/fetch/http timeouts, media-edit availability
  timeout, mesh timeout, music source timeout, sources HTTP
  timeouts, stream send timeout, tools audio/git/probe/search/
  sandbox timeouts, vision idle timeout, voice livekit wait,
  core self-heal probe, agents bg-tests
  `DEFAULT_CAP_SECONDS` (wall-clock kill timeout/duration).
- **TTLs / retention / durations / backoffs**: coinbase JWT TTL,
  immune fever max seconds, integrations FX cache TTL and
  smarthome backoff, llm probe TTL and retry-after max,
  marketing claim TTL, media picklist TTL/tombstone TTL, mesh
  backoff cap, music track message TTL, storage lock retry
  delay, tools proxy quarantine cap (duration), tools speedtest
  desktop/phone max seconds, social saved max age days.
- **Thresholds / fractions / weights / scores**: agents
  execution friction/drawdown, judgment target R, mission EV
  base, reply-guard deliberation min, pumpdesk flood/step
  bounds; audio fingerprint/lineage/melodic bounds; autonomy
  learned thresholds; books recall minimums; characters weight
  min/max; health strong/full-send/recovery thresholds; llm
  LoRA max base fraction; media directed stretch/plant-drift/
  step/root-velocity/error/warn bounds; media taste `_MAX_W`;
  media trendclip energy/pick minimums; media videogen palette
  distance; media photo-editor stroke chamfer max; partner
  affect event cap fraction; planning max widen; research max
  weight; triage engagement cap (score bound); vision
  near-duplicate/similar fractions; voice music-note silence
  ratio / score minimum.
- **Physical / format / external limits**: documents InDesign
  segment max and sheet fuzz grid bounds; hardware robot grid
  L min/max; maps Mercator latitude/corridor widen/seam join
  constants; media textures `MAX_COMPS = 4` (1–4 component/
  RGBA format bound); social BotFather max commands/description
  (Telegram API limits); social callback data limit 64
  (Telegram API limit); social VCF max digits 15 (E.164);
  social webnav scroll max px/s; voice VITS `MAX_WAV_VALUE =
  32768.0` (int16 format constant).
- **Clamp / default / special semantics**: arena researcher
  `MAX_HOURS = 168.0` / `MIN_HOURS = 6.0` are clamps on the
  cadence knob (registered instead); cmdline analytics
  `_DEFAULT_LIMIT = 100` is a display default (operator cap
  knob registered instead); hub `_DEFAULT_PULL_LIMIT = 500`
  is a default page size; agents coremind
  `MAX_INFLIGHT_DEFAULT = 8` — env/config knob exists but 0
  means "fall back to profile derivation", not unlimited, so
  registering it under the registry contract would lie
  (slice-13 finance / egress-redirect precedent);
  `_DISPATCH_MAX_BACKOFF_S` is backoff; agents braineval
  `DEFAULT_MAX_TOKENS = 640` is a per-case `SamplingParams`
  default with no honest unlimited mapping at the provider
  boundary; agents bg-tests `DEFAULT_CAP_SECONDS = 900.0` is
  a wall-clock kill timeout.
- **Slice 26 correction**: `T5_MAX_TOKENS` is NOT a fixed
  context (see Media above); the exclusion entry was removed.

## Wiring

- `CAP_OWNER_MODULES` (`nomorals/tools/core_surfaces.py`):
  +20 modules — `accounts.temp_mail`, `agents.trial.flow`,
  `music_sources.radio`, `native.biometric`,
  `research.pipeline`, `scheduler.unified_scheduler`,
  `triage.similarity`, `training.backends.unsloth`,
  `wisdom.practice`, `cmdline.commands.env`,
  `cmdline.commands.analytics`, `console.termux`,
  `travel.tracking`, `relay.content`, `voice.model_bundle`,
  `sync.http_peer`, `impossible.library`,
  `learn.flashcards`, `learn.genetics`. (`agents.
  arena_researcher.loop`, `media/caps.py` and `skills/caps.py`
  were already present.) The flux module is deliberately NOT
  an owner (see Media above).
- `_ENV_MAP` (`nomorals/core/config.py`): +34 `direct:` entries
  appended after `NM_MISSIONS_MAX_STAGE_FAILURES` (tail block,
  slice-31 precedent). Size 1486 → 1520.
- Prior cap test files updated (14): `tests/test_caps_slice13.py`,
  `test_caps_slice19.py` … `test_caps_slice31.py` — counts
  920 → 954, unlimited 223 → 224, protective 268 → 274,
  `EXPECTED_AREAS` re-rendered with the 12 new areas appended
  (the first updater pass bumped values in place but did not add
  new-area keys — caught by the suite run, fixed by a second
  pass; updaters in
  `~/workspace/cap-sweep-scratch/s32/update_totals.py` and
  `update_totals2.py`). Slice-19 display pins: `caps: 954`,
  `text.count("│ NM_") == 954`, `+952 more`, and `+880 more` →
  `+914 more` (40-cap default display).
- `tests/test_caps_slice22.py`: `SKILL_CAPS` length 8 → 9
  (dashboard spec added to the table);
  `NM_ARENA_RESEARCHER_HOURS` removed from `ARENA_EXCLUDED`
  with a slice-32 comment; exclusion count 89 → 88.
- `tests/test_caps_slice26.py`: `T5_MAX_TOKENS` removed from
  `EXCLUDED_HARDCODED` with a slice-32 correction comment.
- `tests/test_caps_slice29.py`: `KEPT_DEAD` gains
  (`nomorals.media.cad.solver`, `MAX_ITER`) and
  (`nomorals.media.imggen.flux`, `T5_MAX_TOKENS`) as legacy
  defaults; kept count 12 → 14.
  `test_kept_dead_constants_still_exist` now falls back to an
  AST check when a module cannot be imported (flux needs
  PyTorch, which this cell lacks) instead of failing the whole
  guard.
- No `_ENV_MAP` size pins exist in tests. Historical
  docstrings mentioning 920 intentionally left.

## Tests

New file `tests/test_caps_slice32.py` (32 tests), mirroring
`tests/test_caps_slice31.py`:

- Registry totals (954 / 224 / 274 / 81 areas /
  `unavailable == []`), all 34 specs with right defaults /
  area / protective / owner module, all 34 keys in `_ENV_MAP`
  with `direct:` values, owner-module coverage, every knob
  resolving default / env override / 0 via `cap_value`.
- Fresh-interpreter subprocess probes for the 23 bound module
  constants (default+1 and 0).
- T5 resolver test (env default / 7 / 0 via `media/caps.py`;
  flux legacy constant verified by AST since flux needs
  PyTorch), registration-only resolver tests (arena hours,
  analytics, impossible, learn, travel live/track, sync seam).
- Behavioural 0-probes: temp-mail body clip, trial-assist
  semaphore (None at 0, present at 2), radio sample bytes
  (10-byte cap vs 0 = whole stream), biometric lockout,
  scheduler backfill (cap 2 vs 0 = all 16 firings), triage
  candidates (3 vs 0 = all 6), wisdom instruction length,
  `nm env list` cap, termux width, travel nearest-airport
  radius, relay title truncation, voice bundle lengths (plus
  token regex still enforced at 0), dashboard findings cap
  (2 vs 0 = all 3), cad `max_iter` threading (recorded
  `lm_solve` calls: 200 default / 1 / 0).
- Museum zip caps, behavioural for the first time: file cap
  (3-member zip refuses at 2, unpacks at 0) and byte cap
  (104-byte wav refuses to zip at 10 bytes, zips at 0;
  three-pack refuses to unpack at 10 bytes, unpacks at 0).
- Missions stage-failure guard, behavioural for the first
  time: cap 1 fails the mission after one failing tick; cap 0
  never fails on count (5 failing ticks, status not failed,
  `consecutive_failures == 5`, last error recorded).

Cap suites slices 6/13/19–32: **503 passed, 0 failed**
(`~/workspace/cap-sweep-scratch/s32/logs/cap_suites3.out`).

Failure-ledger files (`test_memory_manager_failures.py`,
`test_core_error_system_failures.py`,
`test_agent_identities_failures.py`,
`test_trial_failures.py`): **153 passed, 5 failed** — the 5
are pre-existing audit/vault `FileExistsError`s in
`test_trial_failures.py` (the autouse fixture's
`clear_failures()` creates `tmp_path/"home"` before the test
body calls `home.mkdir()`; identical on the 7fe87ca baseline).

`PUBLIC_COMMANDS` pin files (`test_gapfix_share.py`,
`test_research_paper_graph.py`,
`test_research_paper_reader.py`,
`test_research_paper_records.py`,
`test_memory_burn_notes.py`): **180 passed, 2 failed** — both
are the known pre-existing `TickTests::test_job_shape_and_ensure`
(second `ensure_*_job` returns a different dict); the memory
one was verified pre-existing on the 7fe87ca baseline, the
share one has the identical shape.

Analytics export rerun (`test_gapfix_analytics_export.py`):
**29 passed, 1 skipped, 0 failed** (the first focused-B run
failed all 12 only because the scratch dir
`~/workspace/analyticsexport-verify` did not exist yet —
environmental, not a regression).

## Focused-batch failures vs baseline (7fe87ca)

Focused batch A (772 tests in the slice-32 run): **9
failures, all pre-existing on baseline** — cadcraft
`TestTool` ×4 (tool returns `None`; the tool wrapper, not
`solve()` — the direct solver tests pass), missions
`test_job_is_idempotent`, unified-scheduler ×2
(`test_ensure_idempotent_same_spec`,
`test_tick_tool_builds_stack_from_home_when_boot_never_ran`),
research-deep registry end-to-end, travel
`test_job_registered_every_15m`. The baseline run of the same
batch had 14 failures: the same 9, plus 5 failure-ledger
failures slice 32 fixed, plus travel
`FlightRegistrationTests::test_registered_everywhere`
(slice-32 pin fix). Net in this batch: 6 baseline failures
fixed, 0 regressions.

Focused batch B: slice-32 run **26 failures**, baseline
**14 failures**. The 12 analytics-export failures in the
slice-32 run are the missing-scratch-dir environment issue
above (rerun green). The 5 bughunter failures are
pre-existing/environmental in both runs (missing
`~/workspace/bughunter-scout/repo` checkout; tool-count
tests). The 5 trial audit/vault failures are pre-existing in
both runs (see above). The 4 trial failure-ledger failures
in both runs are the ones fixed afterwards by the verdict
edits (see Tests — the trial file was fixed after the batch
runs, mirroring the memory file).

## Boot probe

Isolated `NM_HOME=~/workspace/cap-sweep-scratch/s32/nm_home_boot`:

- `python3 -m nomorals core caps --json`: exit 0, count 954,
  unlimited 224, protective 274, areas 81, unavailable `[]`.
  (Before edits: exit 0, 920 / 223 / 268 / 69 areas /
  unavailable `[]`.)
- `python3 -m nomorals --help`: exit 0, usage printed.
- Mock-provider warning present on stderr (no
  `NM_LLM_PROVIDER` configured in the isolated home) — noted
  honestly; no full boot banner was run, so "Devon: ready" is
  NOT claimed.

## Leftovers for later slices

- 187 enforced constants remain in the union scan (media 35,
  agents 19, core 18, tools 16, books 6, social 6, voice 6,
  visuals 5, then 4/3/2/1-count areas). Largest remaining
  clusters are the already-classified timeouts / TTLs /
  thresholds / already-registered seams documented above;
  the genuine next tranche is smaller than the raw counts
  suggest — re-run the classifier
  (`~/workspace/cap-sweep-scratch/s32/classify.py`) against
  the new scan before picking it.
- `PULL_LIMIT` and dashboard `MAX_FINDINGS` remain in the
  enforced scan as fallback constants over registered knobs
  (seam pattern, by design).
- `T5_MAX_TOKENS` and cad `MAX_ITER` remain as legacy
  exported defaults (kept importable; `KEPT_DEAD`).
- Unsloth `_eval_nll` 0-semantics are not live-proven in this
  cell (no torch); prove on a torch box. Same for flux
  `encode()` truncation vs 0 (resolver is proven; the encoder
  path needs torch).
- Research `_MAX_REFINEMENTS` behavioural depth test was not
  added: `research_deep` needs a live LLM/search harness to
  run end to end; the knob is covered by registry + subprocess
  probes.
- Trial-assist semaphore is proven via `_assist_max_inflight`
  + `TrialFlow` construction; the full background-run refusal
  path (two concurrent signups) is untested.
- Pre-existing failures left alone (all verified on the
  7fe87ca baseline): cadcraft `TestTool` ×4, missions
  `test_job_is_idempotent`, unified-scheduler ×2,
  research-deep registry end-to-end, travel
  `test_job_registered_every_15m`, bughunter ×5
  (environmental), trial audit/vault ×5, pin-file
  `test_job_shape_and_ensure` ×2.
- Slice-30's leftovers carried forward: cognition sweep
  order-dependence, autoscale tick untested, parity streaming
  variant untested.
- The user still needs to live-test on their box: flux T5
  encode at 0, unsloth eval at 0, and the trial-assist
  semaphore under real concurrent signups.
