# Caps sweep, slice 33 — tools/mesh/webnav/workspace/music/plugins/ta/travel/webgames/relay/preferences/games/accounts/autonomy/characters/community/commitments/decisions/focus/planning/people/identity/life/family/household (round 11)

Branch `feat/games-classes-improve-slice33`, worktree
`~/workspace/nomorals-2.0-gc-s33`, base `bf00034` on
`feat/games-classes-improve-slice32` (slices 1–32). Commit on the
branch only; do not merge to main; do not push yet.

## Worktree incident

The worktree initially appeared with 7,749 status entries, mostly
thousands of deleted files, consistent with an interrupted
checkout. A first `git restore .` produced a stale-lock style
error; a subsequent restore succeeded. The worktree then reported
branch `feat/games-classes-improve-slice33`, HEAD `bf00034`,
`nothing to commit, working tree clean`, 0 status entries before
edits. `df /tmp` was 1% used (60 KB of 512 MB) at slice start.
All test runs used `TMPDIR=~/workspace/cap-sweep-scratch/s33/tmp`
(workspace disk) and
`PYTHONPATH=/home/hatch/.local/lib/python3.12/site-packages`
(pytest lives in the `~/.local` install, not system Python).

Note for the coordinator: slices 1–30 have since been merged
into main (`a679560`, "Merge games slice30", plus later merges
reportedly reaching `8fbf9f6`); slices 31–32 are not in main.
This slice keeps the assigned base `bf00034` unchanged; no
rebase, no merge of main.

## Census

Live re-measurement before edits (isolated `NM_HOME`,
`python3 -m nomorals core caps --json`, exit 0):

* Registry caps: **954** (unlimited 224, protective 274, areas 81),
  `unavailable: []` — matching slice 32's after-state.
* Constant scans before edits (reused slice-32 scripts):
  * Union scan: **TOTAL 314 / ENFORCED 187 / LEGACY 127**.
  * Slice-19-shape scan: **TOTAL 177 / ENFORCED 106 / LEGACY 71**.

The 187 remaining enforced constants were re-measured and
probed one by one (classifier at
`~/workspace/cap-sweep-scratch/s33/classify.txt`, tagging NM keys
found in each owning file as registered `[R]` or unregistered
`[U]`). Verdict: **none is a genuine unregistered registrable
cap**. They are all either seams — module constants that are only
fallback defaults for already-registered knobs whose resolvers
read env at call time — or exclusions with evidence (timeouts,
TTLs/retention/durations/backoffs, thresholds/fractions/weights/
scores, physical/format/external-API limits, clamps/defaults/page
sizes/sentinels, or knobs whose `0` cannot honestly mean
unlimited). Largest clusters: media 35, agents 19, core 18,
tools 16, then smaller areas. So this slice converts **0 scan
literals** and instead registers **40 env-driven caps that were
already configurable and already had verified `0 = unlimited`
semantics, but had never been registered** — slice 32's
registration-only pattern, at larger scale. (Two further
scheduler knobs were found already registered; see below.)

A sweep of all `NM_*` keys referenced in `nomorals/` found 808
unregistered keys, most of them non-cap config (URLs, tokens,
paths, modes, feature flags, f-string prefixes). Filtering to
cap-shaped names (`MAX` / `LIMIT` / `CAP` / `TTL` / `TIMEOUT`)
gave 107 unregistered cap-shaped keys
(`~/workspace/cap-sweep-scratch/s33/unreg_capshaped.txt`); each
plausible candidate was probed at its resolver/enforcement point
for real enforcement, a single honest default, env read at call
time, `0` meaning unlimited, and not being a timeout/TTL/
threshold/fraction/backoff/physical limit.

## The scheduler keys were already registered (not new)

`NM_SCHEDULER_RUN_HISTORY_LIMIT` (200) and
`NM_SCHEDULER_RESULT_LIMIT` (2000) — the constructor in
`nomorals/agents/scheduler.py` reads them at call time when the
kwargs are `None`, and the slice plan first assumed they were
unregistered. They are not: both were already registered in
`nomorals/agents/limits.py` (module `nomorals.agents.limits`,
already in `CAP_OWNER_MODULES`), both `protective=True`, area
`scheduler`. A first attempt to register them again in
`agents/scheduler.py` failed loudly at the caps probe: the
registry raised "registered twice with different specs"
(different `what` text and `protective` flag), `ok: false`,
count stuck at 994 with the scheduler module listed under
`unavailable`. The duplicate registrations were removed from
`agents/scheduler.py` (import and calls), and the slice-33 test
asserts the existing specs (module `nomorals.agents.limits`,
protective) instead of re-registering them. This is why the
registry grows by 40, not 42, and why the scheduler area count
is unchanged (8).

## Conversions (40 new registry keys)

All are registration-only except the parties track-request limit,
which also gets a behavioural freeze fix. "Protective" means a
finite default with `0` as the unlimited opt-in.

### Tools (1)

* `NM_TOOL_MAX_RESULT_CHARS` — 200000, area `tools`.
  `tools/registry.py:_default_max_result_chars()` reads env per
  call; `_maybe_truncate(result, limit)` returns the whole result
  when `limit <= 0`.

### Mesh (1)

* `NM_MESH_MAX_PAYLOAD_BYTES` — 1048576, area `mesh`,
  protective. `mesh/tasks.py:_payload_limit()` reads env per
  dispatch; the enforcement guard is
  `if _limit and size > _limit`. `MESH_MAX_PAYLOAD_BYTES` stays a
  plain constant (exported in `mesh/__init__.py`); existing mesh
  tests already exercise env `0`.

### Social (1)

* `NM_WEBNAV_MAX_SESSIONS` — 0, area `social`.
  `social/chat/webnav.py:max_nav_sessions()` returns 0 for
  unset/`0`/`unlimited`/`none`; `_nav_slot_semaphore()` returns
  `None` at 0, so no semaphore bound exists by default. This
  module was already in `CAP_OWNER_MODULES`.

### Workspace (2)

* `NM_WORKSPACE_INBOX_MAX_BYTES` — 2147483648, area `workspace`,
  protective.
* `NM_WORKSPACE_INBOX_MAX_FILE_BYTES` — 52428800, area
  `workspace`, protective.
  `workspace/inbox.py:max_inbox_bytes()` /
  `max_file_bytes()` read env per call; enforcement guards are
  truthiness-based. `MAX_INBOX_BYTES` / `MAX_FILE_BYTES` stay
  plain: `tests/test_inbox.py` monkeypatches `MAX_FILE_BYTES`
  and the resolvers use `str(MAX_FILE_BYTES)` as the env
  fallback default, so registration must not change that
  behaviour — it does not.

### Music (1)

* `NM_LYRIC_VIDEO_MAX_BYTES` — 0, area `music`.
  `music/lyric_video.py:lyric_video_max_bytes()` defaults to 0;
  the QA size check is `max_bytes == 0 or size <= max_bytes`.
  `TELEGRAM_MAX_BYTES = 50 * 1024 * 1024` is an opt-in value, not
  a hard cap.

### Plugins (2)

* `NM_PLUGIN_MAX_BYTES` — 104857600, area `plugins`, protective.
* `NM_PLUGIN_MAX_DOWNLOAD_BYTES` — 104857600, area `plugins`,
  protective.
  `plugins/registry.py:max_plugin_bytes()` /
  `max_download_bytes()` use `env_limit` per call; enforcement
  guards are truthiness-based. `NM_PLUGIN_MAX_BYTES` is also
  read in `plugins/shipping.py` with the same 100 MiB default —
  same knob. `MAX_PLUGIN_BYTES` / `MAX_DOWNLOAD_BYTES` stay
  plain.

### TA (2) — new table `nomorals/ta/caps.py`

* `NM_TA_EVIDENCE_MAX_CHARS` — 0, area `ta`.
  `ta/evidence.py:_max_chars()` defaults 0 = no truncation;
  `_cap(text, limit)` returns the whole text when `limit <= 0`.
* `NM_TA_MAX_BARS` — 0, area `ta`.
  `ta/feeds.py:_max_bars(limit)` applies `min(limit, cap)` only
  when `cap > 0`.

### Travel (1)

* `NM_TRAVEL_REFRESH_MAX_ROWS` — 0, area `travel`.
  `travel/refresh.py:configured_max_rows()` defaults to 0; the
  validation guard is `if max_rows > 0 and codes > max_rows`.

### Webgames (1)

* `NM_WEBGAMES_MAX_SLOTS` — 0, area `webgames`.
  `webgames/runner.py:max_slots_setting()` defaults to 0;
  `RunConfig.slots_allowed()` returns the wanted count
  unchanged when the ceiling is 0.

### Relay (3)

* `NM_RELAY_BOARD_LIMIT` — 0, area `relay`.
* `NM_RELAY_REASON_CAP` — 500, area `relay`.
* `NM_RELAY_COMMENT_PREVIEW` — 500, area `relay`.
  `relay/config.py:RelayConfig.from_env()` reads env; board
  rendering uses `links[:cfg.board_limit] if cfg.board_limit
  else links`; `clip_reason` and `clip_preview` are
  truthiness-guarded.

### Preferences (3) — new table `nomorals/preferences/caps.py`

* `NM_PREFS_RANK_LIMIT` — 0, area `preferences`.
* `NM_PREFS_SIGNALS_LIMIT` — 0, area `preferences`.
* `NM_PREFS_READER_MAX_ADJ` — 0.0, area `preferences`.
  The table lives outside `preferences/config.py` because that
  module is stdlib-only by design (and must not gain a
  `register_cap(` call site, per the slice-19 guard).

### Games (2)

* `NM_GAMES_ONBOARDING_BOOST_CAP_XP` — 0, area `games`.
* `NM_GAMES_ONBOARDING_BOOST_CAP_COINS` — 0, area `games`.
  `games/onboarding.py:resolve_boost_cap()` semantics:
  unset/blank/`unlimited`/`none`/`0` → `None` unlimited;
  `decay` → legacy decaying schedule; positive integer → flat
  daily cap; unparsable → unlimited. Registry default `0` is
  honest because the default behaviour is unlimited; the
  non-numeric `decay` opt-in is documented in the `what` text.

### Accounts (1)

* `NM_ACCOUNTS_MAX_LIST` — 0, area `accounts`.
  `tools/accounts.py:_env_cap()` reads env per call; the list
  action truncates only when `bool(cap and len(rows) > cap)` and
  reports the truncation.

### Autonomy (1)

* `NM_AUTONOMY_MAX_PROJECT_STEPS_PER_TICK` — 0, area
  `autonomy`. The cognition tick resolves via
  `knob_int(self.settings, "max_project_steps_per_tick", 0)`;
  `autonomy.knobs.knob()` precedence is settings sections
  (`autonomy`, `agency`, `partner`, then top-level settings) →
  env `NM_AUTONOMY_<NAME>` / `NM_<NAME>` → default. The
  enforcement guard is
  `if max_project_steps and steps_done >= max_project_steps`,
  so 0 is unlimited. `agents/cognition.py` was already in
  `CAP_OWNER_MODULES`.

### Characters (2)

* `NM_CHARACTERS_MAX_MEMORIES` — 0, area `characters`.
* `NM_CHARACTERS_MAX_REFLECTIONS` — 0, area `characters`.
  `characters/character.py` resolvers return `None` for
  unset/invalid/0, meaning unlimited; positive values trim
  memories/reflections.

### Community (1) — the one behavioural fix

* `NM_PARTY_TRACK_REQUEST_LIMIT` — 0, area `community`.
  The old code froze the knob at import:
  `TRACK_REQUEST_LIMIT = int(os.environ.get("NM_PARTY_TRACK_REQUEST_LIMIT", "0") or 0)`,
  and enforcement used that frozen constant. Fixed in
  `community/parties.py`:
  * the constant is now bound via `register_cap(...)`;
  * new `track_request_limit()` resolver returns
    `max(0, int(cap_value("NM_PARTY_TRACK_REQUEST_LIMIT", 0) or 0))`,
    re-reading env at call time;
  * enforcement and the refusal message use the live resolver
    value.
  No tests referenced `TRACK_REQUEST_LIMIT` before; the slice-33
  test now proves the freeze is gone (env `2` refuses a third
  request, env `0` then admits it, in one process, no reimport).
  This module was already in `CAP_OWNER_MODULES`.

### Commitments / decisions / focus (1 each)

* `NM_COMMITMENTS_MAX_LIST` — 0, area `commitments`
  (`commitments/service.py`).
* `NM_DECISIONS_MAX_LIST` — 0, area `decisions`
  (`decisions/service.py`).
* `NM_FOCUS_MAX_LIST` — 0, area `focus`
  (`focus/service.py`).
  Each has `_env_cap()` reading env per call and
  `_capped(rows, cap)` returning all rows when the cap is falsy.

### Planning (4) — new table `nomorals/planning/caps.py`

* `NM_PLANNING_MAX_LIST` — 0, area `planning`.
* `NM_PLANNING_MAX_MC_ITERATIONS` — 0, area `planning`.
* `NM_PLANNING_MAX_MC_STEPS` — 0, area `planning`.
* `NM_PLANNING_MAX_FAILURES` — 0, area `planning`.
  The table lives outside `planning/config.py` because that
  module is stdlib-only by design. Planning failures: the live
  bound is `planning.config.max_failures()` reading
  `NM_PLANNING_MAX_FAILURES`; `_MAX_FAILURES = 0` in
  `planning/failures.py` is only the pre-config fallback.
  `_max_failures()` reading the core ledger is for
  `_trim_ledger`, not the ring maxlen.

### People / identity / life (4)

* `NM_PEOPLE_MAX_RESULTS` — 0, area `people`.
* `NM_PEOPLE_MAX_NOTES` — 0, area `people`
  (`people/service.py`).
* `NM_IDENTITY_MAX_RESULTS` — 0, area `identity`
  (`identity/service.py`).
* `NM_LIFE_MAX_RESULTS` — 0, area `life`
  (`life/service.py`).
  Config dicts use `max(0, _env_int(..., 0))`; 0 means all /
  unlimited. The three modules' docstrings said "Stdlib +
  sibling imports only (layer L1/L2)"; each now notes the leaf
  `core.limits` cap registry as the one exception, since
  `core.limits` is the foundation layer, not a higher layer.

### Family / household (4)

* `NM_FAMILY_MAX_LIST` — 0, area `family`.
* `NM_FAMILY_MAX_AUDIT` — 0, area `family`
  (`cmdline/commands/family.py`).
* `NM_HOUSEHOLD_MAX_LIST` — 0, area `household`.
* `NM_HOUSEHOLD_MAX_AUDIT` — 0, area `household`
  (`household/service.py`).
  Family `_cap()` and household `_env_cap()` read env per call;
  audit/list enforcement treats 0 as all.

## 0-semantics traps found and fixed

* **Scheduler double registration** (above): the first caps
  probe after wiring failed with `ok: false` because the two
  scheduler keys were already registered in
  `nomorals/agents/limits.py` with different `what` text and
  `protective=True`. Removed the duplicates; the test now
  asserts the pre-existing specs. Lesson carried forward: the
  "already registered?" check must query the live registry, not
  just the constructor's env reads.
* **Draft `EXPECTED_AREAS` dropped `"train": 6`**: the
  hand-written dict in the draft slice-33 test summed to 990
  instead of 996; diffing it against the live before-data found
  the missing area (present in slice 32's file). Fixed in the
  test; the totals updaters (which assert the old sum 954 in
  the 15 prior files) were unaffected.
* **Totals correction 996 → 994**: the slice plan assumed 42
  new keys; the live probe proved 40 (the 2 scheduler keys
  were already counted). All totals, area deltas, display pins
  and the draft test were corrected to 994 before the updaters
  ran: count 994, unlimited 256, protective 279, areas 96;
  slice-19 pins `+914 more` → `+954 more` (994 − 40) and
  `+952 more` → `+992 more` (994 − 2).

## Design decisions / exclusions (no new registry key)

The 187 scan constants produced **0 scan-literal conversions**.
The largest clusters and the verdicts that matter most:

* **Seams (fallback defaults over registered knobs, left
  alone):** books `_FEED_SEEN_CAP` / `_FETCH_MAX_BYTES` /
  `_MAX_PASSAGE_BYTES` (monkeypatch seams over registered
  `NM_BOOKS_*`); hub `PULL_MAX_LIMIT` (already registered as
  `NM_HUB_PULL_MAX_LIMIT`) and `_DEFAULT_PULL_LIMIT` (default
  page size); legal `PROTECTIVE_MAX_FAILURES` (resolves through
  registered `NM_LEGAL_MAX_FAILURES`); tools media-edit
  image/video bytes and media-pipeline `DEFAULT_MAX_MB`
  (already registered); visuals bridge body bytes / rate
  requests / rate window and flight max arc/duration (already
  registered); voice cache max bytes/entries (already
  registered); sync preview key cap (registered in
  `sync/config.py`; the engine `PREVIEW_KEY_CAP` is the
  fallback seam); archives extract files/bytes constants
  (0-default seams over registered archive knobs); failure-ledger
  `_MAX_FAILURES = 0` files (all read registered
  `NM_CORE_FAILURES_MAX_ENTRIES` — verified across agents /
  games / llm / marketing / media / museum / os / planning /
  tools / triggers / core failure modules); `sync/http_peer.py:
  PULL_LIMIT = 500` (fallback seam over registered
  `NM_SYNC_PULL_LIMIT`); skills dashboard `MAX_FINDINGS = 5000`
  (fallback seam over registered
  `NM_SKILLS_DASHBOARD_MAX_FINDINGS`); media `T5_MAX_TOKENS`
  and cad `MAX_ITER` (legacy exported defaults; registered
  knobs/resolvers are the live path).
* **Not caps:** `agents/braineval/runner.py:
  DEFAULT_MAX_TOKENS = 640` (per-case `SamplingParams`
  default; the global ceiling knob `NM_LLM_MAX_TOKENS_CAP`
  already exists with 0/unset unlimited);
  `planning/estimates.py: _MAX_WIDEN = 4.0` (clamp on a derived
  uncertainty multiplier — 0 would mean never widen, not
  unlimited); `documents/indd/database.py: SEGMENT_MAX = 0xF70`
  (InDesign binary-format constant); `documents/sheets/fuzz.py:
  _MAX_ROW = 8`, `_MAX_COL = 6` (fuzzer grid bounds);
  `social/chat/webnav.py: _SCROLL_MAX_PX_S = 1600.0` (physical
  scroll-motion bound); `hardware/robot/grid.py: L_MIN = -4.0`,
  `L_MAX = 4.0` (log-odds clamp bounds); `maps/routing.py:
  CORRIDOR_WIDEN_MAX_DEG = 0.08`, `SEAM_JOIN_MAX_M = 10.0`
  (geometric thresholds); `media/textures/tiles.py:
  MAX_COMPS = 4` (RGBA format bound); Telegram limits
  (`BOTFATHER_MAX_COMMANDS = 100`,
  `BOTFATHER_MAX_DESCRIPTION = 256`, `CALLBACK_DATA_LIMIT = 64`,
  `_MAX_DIGITS = 15` = E.164); `voice/vits/audio.py:
  MAX_WAV_VALUE = 32768.0` (int16 format constant);
  `agents/arena_researcher/loop.py: MAX_HOURS = 168.0`
  (clamp bounds on registered `NM_ARENA_RESEARCHER_HOURS`);
  `cmdline/commands/analytics.py: _DEFAULT_LIMIT = 100`
  (display default; operator cap `NM_ANALYTICS_MAX_LIMIT`
  registered in slice 32); `hub/server.py:
  _DEFAULT_PULL_LIMIT = 500` (default page size);
  `stream: _UNLIMITED_PAGE_LIMIT` (sentinel); anime
  `_ANILIST_PAGE_MAX` (source API page size, slice-31 decision).

Verified exclusions with evidence (cap-shaped env keys NOT
converted):

* `NM_CORE_BARCODE_MAX_CANDIDATES` — not registrable: three
  per-call defaults now confirmed in `core/barcode.py`
  (`10000`, `1000` EAN, `5000` C128). Slice 19 already
  excluded it for two defaults; slice 33 found the third call
  site. The existing slice-19 test asserts it is not
  registered.
* `NM_CORE_DISPLAY_MAX_CHARS` — no single default; call sites
  pass `300 / 500 / 0`.
* `NM_CORE_EGRESS_MAX_REDIRECTS` — `0` means no redirects, not
  unlimited; redirect loop shape is `range(max_redirects + 1)`.
* `NM_MEMORY_TOTAL_RECALL_CONTEXT_LIMIT` — `0` falls back to
  default `5`, not unlimited.
* `NM_TRIGGER_WATCH_SEARCH_LIMIT` — search page size clamped
  with `max(1, ...)`; 0 does not mean unlimited. Deliberately
  excluded in slice 20; re-verified.
* `NM_MIND_MAX_INFLIGHT` / coremind `MAX_INFLIGHT_DEFAULT = 8`
  — explicit env/config can win, otherwise profile derivation,
  otherwise fallback constant; resolver returns fallback when
  the value is not positive; 0 means profile derivation /
  fallback, not unlimited.
* Captcha knobs — `NM_CAPTCHA_DAILY_CAP_USD` (default `0.50`),
  `NM_CAPTCHA_MONTHLY_CAP_USD` (default `5.00`; docstring says
  cap 0 disables paid solving entirely),
  `NM_CAPTCHA_PER_DAY` (default `1000`),
  `NM_CAPTCHA_PER_MINUTE` (default `30`; enforcement uses
  `len(stamps) >= cap`, so 0 denies every solve). All four have
  inverted 0 semantics; do not register.
* `NM_LLM_LOCAL_DRAFT_MAX` — `max(1, int(...))`; 0 means one
  draft token, not unlimited.
* Scheduler profile-adapted knobs —
  `NM_SCHEDULER_MAX_CONCURRENT` (settings/env can override, but
  constructor profiles termux vs others and floors with
  `max(1, ...)`; 0 does not mean unlimited),
  `NM_SCHEDULER_DETACHED_CAP` (default profile-adapted: termux
  `2`, laptop `4`, otherwise `8`, also at least
  `2 * max_concurrent`; no single default),
  `NM_SCHEDULER_DUE_BATCH` (default `32` on termux, `128`
  otherwise; no single default).
* `NM_TRAVEL_REFRESH_MAX_DROPPED_FRACTION` — fraction; `1`
  means accept anything.
* `NM_TA_COINBASE_PAGE_CANDLES` — page chunk clamped to the
  exchange maximum 300.
* `NM_PREFS_FILTER_THRESHOLD` — learned-score floor, default
  `-1.5`; a threshold, not a bound.
* Timeouts/TTLs: audio subprocess, AV engine timeouts,
  Blender, delegation worker, download, font preview queue, HF
  catalog, finance TTLs, LLM timeout, net probe, OSINT, plugin
  entry/test, provision, sync, takeover, tempmail TTL, web
  timeout, mind inflight timeout, partner typing cap seconds.
* Thresholds/fractions/weights: soundscape slider dB bounds,
  novel AI-tell/repeat/voice-drift maxima, resource
  throttle/pressure thresholds, prefs reader weight, location
  share duration.
* Config-only / settings-mapped keys with no clear
  cap-registry enforcement/default/0 contract proven in this
  slice: `NM_MAX_SUBAGENTS`, `NM_DELEGATION_MAX_WORKERS`,
  `NM_NET_MAX_PROBE_PORTS`, `NM_NEWS_CATCHUP_MAX`,
  `NM_CHAT_MEDIA_MAX_MB`.
* False positives / prefix fragments: e.g.
  `NM_EXECBOX_ALLOW_FIX_ESCAPE` (matched only because
  "ESCAPE" contains "CAP"); captcha mode/solver keys; f-string
  prefixes such as `NM_MEDIA_MAX_`, `NM_EXPLORE_STORE_MAX_`,
  `NM_BROWSER_SNAPSHOT_MAX_`, `NM_COMMERCE_FEE_CAP_`,
  `NM_MEDIA_EDIT_CAPTION_`, `NM_CORE_BARCODE_MAX_C`.

## Wiring

* `CAP_OWNER_MODULES` (`nomorals/tools/core_surfaces.py`):
  295 → **317** modules. Added 22: `nomorals.tools.registry`,
  `nomorals.mesh.tasks`, `nomorals.workspace.inbox`,
  `nomorals.music.lyric_video`, `nomorals.plugins.registry`,
  `nomorals.ta.caps`, `nomorals.travel.refresh`,
  `nomorals.webgames.runner`, `nomorals.relay.config`,
  `nomorals.preferences.caps`, `nomorals.games.onboarding`,
  `nomorals.tools.accounts`, `nomorals.characters.character`,
  `nomorals.commitments.service`, `nomorals.decisions.service`,
  `nomorals.focus.service`, `nomorals.people.service`,
  `nomorals.identity.service`, `nomorals.life.service`,
  `nomorals.cmdline.commands.family`,
  `nomorals.household.service`, `nomorals.planning.caps`.
  Already present (not re-added): `nomorals.social.chat.webnav`,
  `nomorals.agents.cognition`, `nomorals.community.parties`,
  `nomorals.agents.limits` (scheduler keys).
  `nomorals.agents.scheduler` was deliberately NOT added: it
  registers nothing after the duplicate removal.
* `_ENV_MAP` (`nomorals/core/config.py`): 25 new `direct:`
  entries appended after the slice-32 block — tools result
  chars, mesh payload, inbox bytes ×2, TA ×2, travel refresh
  rows, webgames slots, relay ×3, games boost ×2, accounts
  list, autonomy steps, characters ×2, party track limit,
  commitments/decisions/focus lists, planning ×4. The other 17
  keys already had entries and were not duplicated; the two
  plugin entries stay settings paths
  (`"NM_PLUGIN_MAX_BYTES": "plugins.max_bytes"`,
  `"NM_PLUGIN_MAX_DOWNLOAD_BYTES": "plugins.max_download_bytes"`),
  not `direct:` — changing them could break settings
  resolution.
* New registration-table modules follow the
  `nomorals/skills/caps.py` pattern (module docstring with
  per-key 0-semantics evidence and deliberate exclusions, a
  caps tuple, then a registration loop): `nomorals/ta/caps.py`,
  `nomorals/preferences/caps.py`, `nomorals/planning/caps.py`.
* Slice-19 guard stays green: every `register_cap` /
  `_register_cap` call-site module is in `CAP_OWNER_MODULES`.
  The new table modules live outside the stdlib-only
  `planning/config.py` and `preferences/config.py` precisely so
  those files gain no `register_cap(` call site.

## Tests

New: `tests/test_caps_slice33.py` (31 tests), covering

* registry totals (994 / 256 / 279 / 96 areas, `unavailable ==
  []`) and the full `EXPECTED_AREAS` dict;
* all 42 specs (40 new + 2 already-registered scheduler keys)
  with default / area / protective / owning module;
* `_ENV_MAP` membership for all 42 keys, `direct:` form for
  all except the two plugin settings-path keys;
* owner-module coverage for every spec module;
* `cap_value` default / override / `0` for every knob;
* fresh-interpreter subprocess probes for the one bound
  constant (parties `TRACK_REQUEST_LIMIT`: env `7` → 7,
  env `0` → 0, unset → 0);
* resolver tests for tools, mesh, webnav, inbox, lyric video,
  plugins, TA, travel refresh, webgames, relay, prefs, games
  boost, accounts, autonomy, characters, scheduler, parties,
  service list caps, planning, people/identity/life,
  family/household — including behavioural 0-probes (party
  track cap binds at 2 and lifts at 0 in one process;
  `apply_boost` pays the full 100 XP bonus uncapped and 50
  with a 50 cap, reporting the 50 held back);
* exclusions-not-registered (barcode candidates, display max
  chars, egress redirects, memory recall context limit,
  trigger watch search limit, coremind inflight, captcha ×4,
  LLM draft max, scheduler profile-adapted ×3, travel dropped
  fraction, TA Coinbase page candles, prefs filter threshold).

Totals pins in the 15 prior cap test files
(`test_caps_slice13.py`, `test_caps_slice19.py`–
`test_caps_slice32.py`) were updated by the slice-33 updater
scripts (`~/workspace/cap-sweep-scratch/s33/update_totals.py`,
`update_totals2.py`): count 954 → **994**, unlimited 224 →
**256**, protective 274 → **279**, area deltas (scheduler +0),
15 new areas appended, slice-19 display pins updated.

Results:

* Cap suites before edits (clean tree, slices 6/13/19–32):
  **503 passed, 0 failed.**
* Cap suites after edits (slices 6/13/19–33): **534 passed, 0
  failed** (503 + 31 new).
* New slice-33 tests alone: **31 passed, 0 failed.**
* Focused batch before edits (15 files touching the converted
  areas): **340 passed, 29 failed** (pre-existing failures —
  deadthings party tests, scheduler-failures tests, inbox CLI
  timeouts, planning/focus honesty test, airport refresh
  validation, music tagging/downloader; exact list in
  `~/workspace/cap-sweep-scratch/s33/focused_base_failed.txt`).
* Focused batch after edits (same 15 files): **340 passed, 29
  failed, 1 skipped, 1 error** — the FAILED-id set is identical
  to the baseline (29 = 29, no new failures, none fixed). The
  failures are pre-existing and untouched by this slice.

Scans after edits: union **314 / 187 / 127**, slice-19-shape
**177 / 106 / 71** — byte-identical to before (sorted diffs
empty), as expected: no scan literal was converted.

## Boot probe

Isolated `NM_HOME=~/workspace/cap-sweep-scratch/s33/nm_home_boot`:

* `python3 -m nomorals core caps --json` — exit 0, `ok: true`,
  count **994**, unlimited **256**, protective **279**, areas
  **96**, `unavailable: []`.
* `python3 -m nomorals --help` — exit 0, full usage printed.
* The usual mock-provider warning is present (no
  `NM_LLM_PROVIDER` configured in this cell — Devon runs on
  the scripted mock provider). "Devon: ready" was not observed
  and is not claimed; the probe above is the caps view only.

## Leftovers for later slices

* The 187 scan constants remain as seams/exclusions; do not
  re-convert them without new evidence. `PULL_LIMIT` and
  dashboard `MAX_FINDINGS` remain enforced-scan fallback seams
  by design; `T5_MAX_TOKENS` and cad `MAX_ITER` remain legacy
  exported defaults.
* Barcode candidates, display max chars, egress redirects,
  memory recall context limit, trigger watch search limit,
  coremind inflight, captcha caps, LLM draft max, scheduler
  profile-adapted knobs, travel dropped fraction, TA Coinbase
  page candidates, and prefs filter threshold remain
  unregistered for the evidence above.
* Config-only / settings-mapped cap-shaped keys
  (`NM_MAX_SUBAGENTS`, `NM_DELEGATION_MAX_WORKERS`,
  `NM_NET_MAX_PROBE_PORTS`, `NM_NEWS_CATCHUP_MAX`,
  `NM_CHAT_MEDIA_MAX_MB`) were not converted — no clear
  cap-registry enforcement/default/0 contract was proven in
  this slice.
* The "already registered?" check for future tranches must
  query the live registry (the scheduler keys proved that
  probing only the constructor's env reads misses existing
  registrations in `agents/limits.py`-style tables).
* Any live-box verification still owed from prior slices
  remains owed; this slice does not claim user-box proof.
