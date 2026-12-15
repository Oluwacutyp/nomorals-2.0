# Caps sweep — slice 26 (round 8: maps/community/core/media/music/shows/games/memory/llm hardcoded constants)

Branch: `feat/games-classes-improve-slice26` (base `3c6e05d`, slice 25).
Registry before: **658 caps** (206 unlimited, 188 protective).
Registry after: **719 caps** (209 unlimited, 203 protective) — **+61 new keys from 62 conversions** (one is an identical-spec re-registration of an existing key).

## Worktree incidents (before starting)

The `nomorals-2.0-gc-s26` worktree arrived mid-checkout again:
the first `git status` showed 7,731 staged deletions with
`index.lock` held in the worktree's git dir. Then the directory
vanished entirely (concurrent cleanup) while the branch
`feat/games-classes-improve-slice26` still existed at `3c6e05d`.
Recreated with `git worktree prune` + `git worktree add
~/workspace/nomorals-2.0-gc-s26 feat/games-classes-improve-slice26`
from the main repo and verified clean at `3c6e05d` before
touching anything.

## Census (before building)

Per the census skill: slice 25's scan was re-measured live on
this branch. Two scans were (re)built in
`~/workspace/cap-sweep-scratch/` (the prior `/tmp` scripts were
gone):

- `cap_scan26.py` (union scan: prefix `MAX_`/`_MAX`, suffix
  `_MAX/_LIMIT/_CAP/_TIMEOUT/_TTL/_MIN`, infix
  `_(MAX|CAP|LIMIT)_`, module-level numeric constants, Name-use
  = enforced): **663 total, 428 enforced, 235 legacy**.
- `cap_scan26c.py` (slice-19 shape only: prefix `MAX_` only,
  suffix as above, NO infix, NO `_MAX` prefix): **330 total,
  182 enforced, 148 legacy**. Total 330 exactly matches slice
  25's post-slice total; enforced 182 vs slice 25's 106 (the
  difference is not explained by name-only converted-exclusion
  — a name-only exclusion pass removed only 7). Treat the scan
  as a trend, not an audit.

Registry baseline verified live: **658 caps, 206 unlimited,
188 protective**, `caps_data()` unavailable `[]`.

Every converted constant was probed at its enforcement point
first. The recurring trap, again: a plain `items[:N]` slice
returns *nothing* when N is 0, `items[-N:]` returns *everything*
when N is 0, `min(0, x)` is 0, `max(1, ...)` forces 1, `or
DEFAULT` fallbacks swallow an explicit 0, default-arg bindings
freeze the import-time value, `read(0)` is `b""`, and
`deque(maxlen=0)` holds nothing — so 0 = unlimited has to be
built at each site, never assumed from the constant's name.
New variants of the trap this slice:

- **SQL `LIMIT 0` returns nothing.** The arena scan
  (`games/analysis.py`) omits the `LIMIT` clause entirely at
  0 instead of binding 0.
- **`min(cap, x) / cap` divides by zero.** The mastery score
  (`games/mastery.py`) takes the raw-score branch at 0.
- **A 0 cap that is also a loop divisor.** The film moment
  downsample (`games/film.py`) divides by `max_moments`; the
  ffmpeg `-frames:v` flag is omitted at 0 instead of passing 0.
- **A 0 cap as a rate-limit budget.** The relay accept-fail
  check (`games/relay.py`) `len(fails) >= 0` is always true, so
  the whole predicate is guarded by the cap's truthiness.
- **A 0 cap as a burn-log trim.** `del log[:len(log) - 0]`
  (`memory/ephemeral_notes.py`) deletes the whole log; the
  trim is skipped at 0.
- **A 0 cap as a recall limit.** `recall(limit=0)` fetches
  nothing (`memory/proactive.py`); 0 passes `limit=None`.
- **A 0 cap as a style ceiling.** `NM_MAPS_COORDS_MAX_ZOOM=0`
  broke `import nomorals.maps` outright (see Corrections).

## What this slice converted (62)

### Part A — 10 MAPS caps

| knob | default | protective | enforcement point (0 = …) |
|---|---|---|---|
| `NM_MAPS_COORDS_MAX_ZOOM` | 22 | 🛡 | `maps/coords.py:108,142,211` (range checks guarded; 0 = any non-negative zoom) |
| `NM_MAPS_GAZETTEER_MAX_ZOOM` | 14 | 🛡 | `maps/gazetteer.py:624` (index scan filter guarded; 0 = scan every zoom) |
| `NM_MAPS_GEOJSON_MAX_FEATURES` | 10000 | 🛡 | `maps/geojson.py:148` (walk errors past the cap; guarded) |
| `NM_MAPS_GEOJSON_MAX_POSITIONS` | 100000 | 🛡 | `maps/geojson.py:82` (`count_position` returns False past the cap; guarded) |
| `NM_MAPS_OVERLAYS_MAX_OVERLAY_FEATURES` | 500 | 🛡 | `maps/overlays.py` (overlay feature bound guarded) |
| `NM_MAPS_OVERLAYS_MAX_OVERLAY_POINTS` | 20000 | 🛡 | `maps/overlays.py` (overlay point bound guarded) |
| `NM_MAPS_RENDER_MAX_OUTPUT_PX` | 4096 | 🛡 | `maps/render.py:136` (output-size range guarded) |
| `NM_MAPS_RENDER_MAX_RENDER_TILES` | 256 | 🛡 | `maps/render.py:153` (tile-count trim guarded) |
| `NM_MAPS_ROUTING_MAX_CORRIDOR_TILES` | 1024 | 🛡 | `maps/routing.py` (corridor tile bound guarded) |
| `NM_MAPS_ROUTING_SNAP_MAX_M` | 500.0 | | `maps/routing.py:1057` (`_snap_candidates` default arg; `if not max_m or dist <= max_m`) |

### Part B — 6 COMMUNITY caps

| knob | default | protective | enforcement point (0 = …) |
|---|---|---|---|
| `NM_COMMUNITY_DIGEST_LIMIT` | 20 | | `community/digest.py:155` (default arg; `take()` on all four sections) |
| `NM_COMMUNITY_GROUP_REAL_ESTATE_INDEX_MIN` | 600 | | `community/group_real_estate.py:447` (clamp split into guarded max/min) |
| `NM_COMMUNITY_GROUP_REAL_ESTATE_INDEX_MAX` | 2500 | | same |
| `NM_COMMUNITY_GROUP_REAL_ESTATE_BASE_CAP_DAYS` | 7 | | `community/group_real_estate.py` (guarded `min(cap, periods)`) |
| `NM_COMMUNITY_GROWTH_CLUSTER_LIMIT` | 5 | | `community/growth.py:216` (default arg; 0 keeps every cluster) |
| `NM_COMMUNITY_PARTIES_STREAK_BONUS_CAP` | 10 | | `community/parties.py:1266` (guarded `min`) |

### Part C — 7 CORE caps

| knob | default | protective | enforcement point (0 = …) |
|---|---|---|---|
| `NM_DECODER_MATERIALIZE_BYTES` | 33554432 | 🛡 | `core/decoder.py:1497` (`materialize_limit()` resolver; env already read, 0 = never spool for size) |
| `NM_FAILURE_STATUS_LIMIT` | 20 | | `core/failure_registry.py:146` (`_status_limit` resolver; explicit `<= 0` = all) |
| `NM_CORE_PROCESS_ISOLATION_MAX_PIPE_BYTES` | 0 | | `core/process_isolation.py:71` (default arg; 0 = unlimited pipe read — the default) |
| `NM_CORE_HTTP_MAX_BODY_BYTES` | 0 | | `core/http.py:413` (default arg; 0 = unlimited body read — the default) |
| `NM_CORE_HTTP_MAX_DECOMPRESSED_BYTES` | 0 | | `core/http.py:414` (default arg; 0 = unlimited decompressed output — the default) |
| `NM_CORE_INFERENCE_JOBS_MAX_ATTEMPTS` | 3 | | `core/inference_jobs.py:138` (`_row_max_attempts`; enforcement already `max_attempts > 0`) |
| `NM_HEAL_PROBE_MAX_OUTSTANDING` | 4 | | `core/self_heal.py` (`_probe_budget()` already env-driven; Termux fallback 1 preserved) |

### Part D — 13 MEDIA caps

| knob | default | protective | enforcement point (0 = …) |
|---|---|---|---|
| `NM_MEDIA_CONTENTOPS_BEATS_MAX_BPM` | 200.0 | | `media/contentops/beats.py` (0 → 240.0 in `detect_beats_full`, the tracker's full range) |
| `NM_MEDIA_CONTENTOPS_PUBLISH_X_MAX_TWEET_VIDEO_SECONDS` | 140 | 🛡 | `media/contentops/publish/x.py` (video-length bound) |
| `NM_MEDIA_DIRECTED_RENDER_CRITIQUE_MAX_CRITIQUES` | 200 | | `media/directed/render_critique.py:172` (`deque(maxlen=_MAX_CRITIQUES or None)`) |
| `NM_MEDIA_DJ_ENGINE_TASTE_W_MAX` | 3.0 | | `media/dj_engine.py:1072,1078` (weight/bias clamp skipped at 0, both sites) |
| `NM_MEDIA_DOWNLOAD_FAILURES_MAX_ENTRIES` | 200 | | `media/download_failures.py:294` (`tail()` in `_save_locked`) |
| `NM_MEDIA_DOWNLOAD_PLATFORM_CAP_BYTES` | 52428800 | 🛡 | `media/download_service.py` (verified cap=0 flows as unlimited through video_download/downscale_to_fit) |
| `NM_MEDIA_EFFECTS_COMPOSITION_HTML_MAX_BYTES` | 2000000 | 🛡 | `media/effects/composition.py:172` (html-layer size check guarded) |
| `NM_MEDIA_FILM_SOURCES_MAX_CHANGES` | 100 | | `media/film_sources.py:1128` (`tail()` in `record_change`) |
| `NM_MEDIA_G2P_LEARNED_MAX_DECODE_STEPS` | 20 | | `media/g2p_learned/model.py` (while-loop rebuilt, EOS break; 0 = decode to EOS) |
| `NM_MEDIA_PHOTO_MAX_ITEMS` | 1000000 | 🛡 | `media/photo_editor/descriptor.py:248` (identical-spec re-registration of the key first registered in `nomorals/media/caps.py`; registry module stays `nomorals.media.caps`) |
| `NM_MEDIA_SOURCE_REGISTRY_MAX_CANDIDATES` | 200 | | `media/source_registry.py:1691` (eviction guard) |
| `NM_MEDIA_SOURCE_REGISTRY_MAX_SHED` | 50 | | `media/source_registry.py:1081,1800` (`tail()` on the shed list, both sites) |
| `NM_FONT_PREVIEW_MAX_CONCURRENT` | 4 | | `media/typography/preview.py:287` (area `media` — exception to key-segment area derivation; 0 accepted, semaphore None, acquire/release guarded) |

### Part E — 2 MUSIC caps

| knob | default | protective | enforcement point (0 = …) |
|---|---|---|---|
| `NM_MUSIC_RECENT_LIMIT` | 50 | | `music/ambiguous.py:483,545,558` (fixed the `max(1, int(x or DEFAULT))` trap — 0 honoured, negatives fall back to the default; `tail()` trims, two sites) |
| `NM_MUSIC_RADIO_SEARCH_LIMIT` | 8 | | `music/radio.py:486` (`_search` translates 0 → 1000 per source, slice-25 sandbox precedent) |

### Part F — 5 SHOWS caps

| knob | default | protective | enforcement point (0 = …) |
|---|---|---|---|
| `NM_SHOWS_MAX_CATCHUP_EPISODES` | 7 | | `shows/scheduling.py:131` (`_env_int` resolver; 0 → None = unlimited) |
| `NM_SHOWS_MAX_PULSE_SEGMENTS` | 8 | | `shows/scheduling.py:136` (same resolver) |
| `NM_SHOWS_MAX_RESEARCH_SEGMENTS` | 3 | | `shows/scheduling.py:141` (same resolver) |
| `NM_SHOWS_MAX_SEGMENT_CHARS` | 2000 | 🛡 | `shows/scheduling.py:104` (segment trim guarded) |
| `NM_SHOWS_MAX_INTERVAL_SECONDS` | 604800 | | `shows/scheduling.py` (same resolver; 0 = no maximum interval) |

### Part G — 8 GAMES caps

| knob | default | protective | enforcement point (0 = …) |
|---|---|---|---|
| `NM_GAMES_ANALYSIS_SCAN_LIMIT` | 200 | | `games/analysis.py:56` (SQL `LIMIT ?` omitted at 0 — `LIMIT 0` returns nothing) |
| `NM_GAMES_ANALYSIS_PATTERN_LIMIT` | 50 | | `games/analysis.py:112` (accumulation break guarded) |
| `NM_GAMES_ANALYSIS_FORM_LIMIT` | 8 | | `games/analysis.py:317` (`take()`) |
| `NM_GAMES_MASTERY_DEFAULT_SCORE_CAP` | 300 | | `games/mastery.py:140` (0 = raw best score, `min(100, best)` — no normalization denominator; per-game caps in `_GAME_SCORE_CAPS` unaffected) |
| `NM_GAMES_MATCHMAKING_RD_CAP` | 350.0 | | `games/matchmaking.py:195` (sqrt only, uncapped, at 0) |
| `NM_GAMES_RELAY_ACCEPT_FAIL_LIMIT` | 5 | | `games/relay.py:262` (whole predicate guarded — `len(fails) >= 0` is always true) |
| `NM_GAMES_FILM_MAX_MOMENTS` | 8 | | `games/film.py:179,224` (downsample guard — 0 would divide by zero; ffmpeg `-frames:v` omitted at 0) |
| `NM_GAMES_REPLAY_MAX_EVENTS` | 24 | | `games/replay.py:99` (`take()`; the "+N more" line was already len-guarded) |

### Part H — 4 MEMORY caps

| knob | default | protective | enforcement point (0 = …) |
|---|---|---|---|
| `NM_MEMORY_EPHEMERAL_NOTES_BURN_LOG_MAX` | 200 | | `memory/ephemeral_notes.py:232` (trim skipped at 0 — `del log[:len(log) - 0]` would delete everything) |
| `NM_MEMORY_EPHEMERAL_NOTES_MAX_NOTE_CHARS` | 100000 | 🛡 | `memory/ephemeral_notes.py:243` (seal-length refusal guarded) |
| `NM_MEMORY_MANAGER_CORE_BLOCK_LIMIT` | 2000 | | `memory/manager.py:424` (constant only — the setting already maps 0 to unlimited, `10**18` + unlimited flag) |
| `NM_MEMORY_PROACTIVE_LIMIT` | 3 | | `memory/proactive.py:34` (`surface()` recall `limit=None if not limit else limit * 2`; break guarded) |

### Part I — 7 LLM caps

| knob | default | protective | enforcement point (0 = …) |
|---|---|---|---|
| `NM_PROMPT_MAX_EXAMPLE_CHARS` | 2000 | | `llm/prompt_compiler.py:441` (`_clip` already treats `<= 0` as no cut) |
| `NM_PROMPT_MAX_CHARS` | 20000 | | `llm/prompt_compiler.py` (trim helper already returns the text whole at `cap <= 0`) |
| `NM_PROMPT_MAX_DEMOS` | 4 | | `llm/prompt_compiler.py:618,749` (`take()` in `_select_demos`; the `sig.max_demos or DEFAULT` fallback replaced with an `is not None` pass-through so an explicit 0 survives) |
| `NM_PROMPT_MAX_COUNTER_EXAMPLES` | 2 | | same |
| `NM_SPECIALIST_MAX_FEATURES` | 64 | | `llm/specialists.py:372` (constant only — enforcement already `cap > 0`) |
| `NM_LLM_GUARDRAILS_MAX_OUTPUT_CHARS` | 20000 | | `llm/guardrails.py:594` (constant only — enforcement already `max_output_chars > 0`) |
| `NM_LLM_GUARDRAILS_MAX_RECENT` | 20 | | `llm/guardrails.py:427` (guard + `tail()`) |

## Wiring

- `CAP_OWNER_MODULES` in `nomorals/tools/core_surfaces.py`
  gained **43 modules** (maps 6, community 4, core 6, media
  12, music 2, shows 1, games 6, memory 3, llm 3).
- `_ENV_MAP` in `nomorals/core/config.py` gained **59 new keys**
  (alphabetical insertion; `NM_DECODER_MATERIALIZE_BYTES` and
  `NM_HEAL_PROBE_MAX_OUTSTANDING` were already mapped from
  Part A, and `NM_MEDIA_PHOTO_MAX_ITEMS` was already mapped
  to `nomorals/media/caps.py` — not duplicated).
- Totals + `EXPECTED_AREAS` updated in
  `tests/test_caps_slice13.py`, `tests/test_caps_slice19.py`
  (also the caps-view counts: header `caps: 719`, default view
  `+679 more`, zero-show 719, small-number `+717 more`),
  `tests/test_caps_slice20.py`, `tests/test_caps_slice21.py`,
  `tests/test_caps_slice22.py`, `tests/test_caps_slice23.py`,
  `tests/test_caps_slice24.py`, `tests/test_caps_slice25.py`.
- Slice 23's exclusion list dropped two entries it had
  excluded as game design params — `_DEFAULT_SCORE_CAP` and
  `_RD_CAP` — because this slice converted both, with the
  0-semantics proven at their enforcement points.

## Corrections found while probing

- **`maps/style.py` MAX_ZOOM=0 broke the import.** Setting
  `NM_MAPS_COORDS_MAX_ZOOM=0` made `import nomorals.maps`
  raise `StyleError: style layer 'waterway': bad zoom range
  8..0`: the style layer's default `max_zoom` was the cap
  itself (0), and validation required `min_zoom <= max_zoom
  <= MAX_ZOOM`. Fixed in `nomorals/maps/style.py`: the layer
  default is now `_DEFAULT_LAYER_MAX_ZOOM` (the cap's own
  default, 22, when the cap is 0), the ceiling check only
  applies when the cap is nonzero, and `from_dict` uses the
  same fallback. Covered by a behavioural test
  (`test_maps_style_layer_survives_zero_max_zoom`) and by the
  env→constant subprocess probe, which imports the whole maps
  package at 0.
- **`media/photo_editor/descriptor.py` import depth:** the
  file sits two levels below `nomorals/`, so `from
  ..core.limits` resolved to the nonexistent
  `nomorals.media.core` and the module failed to import
  (caught by `caps_data()`: `unavailable` listed it). Fixed
  to `from ...core.limits`.
- **`music/ambiguous.py` `max(1, int(x or DEFAULT))` trap:**
  the old normalisation forced any 0 limit to 1 and any
  falsy value to the default; 0 is now honoured and only
  negatives fall back to the default.
- **`llm/prompt_compiler.py` `or` fallback trap:** `sig.max_demos
  or DEFAULT_MAX_DEMOS` silently replaced an explicit 0 with
  the default; replaced with an `is not None` pass-through
  (the `_pick` resolver already passes 0 through).
- **`memory/proactive.py` recall limit:** `recall(limit=0)`
  fetches nothing, so 0 now passes `limit=None`.

## Excluded (probed, with evidence)

Hardcoded constants deliberately **not** converted:

- **Timeouts / durations / TTLs, not caps** (slice-21
  precedent — 0 would mean "no timeout" (hang forever) or a
  0-second window (refuse everything)):
  `_PROBE_TIMEOUT` (6.0, `core/self_heal.py`),
  `PICK_TTL` / `PICK_TOMBSTONE_TTL` (1800.0,
  `media/picklist.py`), `_FETCH_TIMEOUT` (15.0,
  `media/play_album.py`), `_HTTP_TIMEOUT` (20.0,
  `media/sources.py` and `media/spotify_meta.py`),
  `_PROVISION_TIMEOUT` (1800, `media/edit_engine/
  render3d_rust.py`), `TRACK_MESSAGE_TTL` (86400.0,
  `music/mylist.py`), `SOURCE_TIMEOUT` (15.0,
  `music/sources.py`), `_PROBE_TTL` (60.0, `llm/power.py`).
- **Domain / math / architecture constants:** 0 has no
  meaning as "unlimited" — `MERCATOR_MAX_LAT` (85.05112878,
  `maps/coords.py`, the Web-Mercator edge), `MAX_COMPS` (4,
  `media/textures/tiles.py`, the RGBA channel count — there
  is no 5th channel), `T5_MAX_TOKENS` (512,
  `media/imggen/flux.py`, the T5 encoder's fixed context).
- **Thresholds / ratios / floors:** 0 flips a classification,
  breaks the math (a scoring denominator), or zeroes a
  segment — it never lifts a bound:
  `_PLANT_DRIFT_LIMIT` (0.02) and `_STEP_LIMIT` (0.25,
  `media/directed/render_critique.py`),
  `_V_MAX_WARN` (3.0), `_V_MAX_ERROR` (6.0), `_ROOT_V_MAX`
  (2.5, `media/directed/validate.py`), `_MAX_STRETCH`
  (1.35, `media/directed/motion_score.py`),
  `STROKE_CHAMFER_MAX` (20.0,
  `media/photo_editor/effects.py`), `HIGH_ENERGY_MIN` (6.5),
  `QUICK_HIT_MIN` (5.5), `TOP_PICK_MIN` (7.5,
  `media/trendclip/scoring.py`), `PROACTIVE_THRESHOLD`
  (0.55, `memory/proactive.py`), `MIN_INTERVAL_SECONDS`
  (300, `shows/scheduling.py`), `_LORA_MAX_BASE_FRACTION`
  (0.4, `llm/local_server.py`), `_IN_LEG_RETRY_AFTER_MAX_S`
  (5.0, `llm/providers/openai_compat.py` — 0 would never
  honour Retry-After, not unlimited),
  `SEAM_JOIN_MAX_M` (10.0, `maps/routing.py`, a geometry
  tolerance used as divisor/cell size),
  `CORRIDOR_WIDEN_MAX_DEG` (0.08, `maps/routing.py`, a
  widening-ladder ceiling built eagerly by geometric growth).
- **No unlimited representation:** `_JUDGE_MAX_TOKENS` (600,
  `llm/adjudicate.py`) — `SamplingParams.clamped()`
  (`llm/base.py:432`) forces `max(1, max_tokens)`, so 0
  collapses to a 1-token reply; `to_openai()` always sends
  max_tokens. Supporting None is out of slice scope.
- **Definition-only legacy, no enforcement site anywhere in
  the repo** (repo-wide grep finds only the definition line):
  `RATE_LIMIT_PER_HOUR` (90, `social/adapters/postiz.py`),
  `DEFAULT_MAX_ACTORS` (32, `media/edit_engine/spawn.py` —
  its would-be key `NM_MEDIA_SPAWN_MAX_ACTORS` is already
  registered by another module, so it is asserted separately
  in the slice-26 test).

## Precise-scan remainder (re-measured after this slice)

Union scan (`cap_scan26.py`): **603 total, 368 enforced, 235
legacy** (was 663 / 428 / 235; enforced −60 — the 62
conversions minus the two Part A constants
`MATERIALIZE_LIMIT` and `_PROBE_MAX_OUTSTANDING`, which were
already `register_cap` calls before the scan ran and so were
never counted as numeric literals). Enforced remaining by
area: agents 77, media 41, tools 37, social 22, core 18,
codews 12, voice 11, storage 8, books 6, immune 6, api 5,
llm 5, visuals 5, workspace 5, anime 4, archives 4, audio 4,
hub 4, partner 4, stream 4, vision 4, characters 3,
documents 3, health 3, maps 3, memory 3, missions 3, sync 3,
accounts 2, autonomy 2, and singletons.

Slice-19-shape scan (`cap_scan26c.py`): **293 total, 145
enforced, 148 legacy** (was 330 / 182 / 148; enforced −37).
Enforced remaining by area: media 21, agents 20, tools 12,
codews 5, core 5, social 5, anime 4, books 4, hub 4, audio 3,
characters 3, health 3, missions 3, stream 3, sync 3,
voice 3, autonomy 2, cmdline 2, execbox 2, goals 2,
hardware 2, impossible 2, integrations 2, mesh 2, music 2,
partner 2, sources 2, storage 2, triage 2, agency 1, plus
singletons. **Maps, community, shows, games, memory and llm
are at 0 enforced by this scan** (their remaining entries in
the union scan are infix names, timeouts and thresholds).
(The scans are heuristic — area counts shift as constants
become env-driven, and converted-detection is name-only, so
a converted name shared with another module can misflag
that module's constant; treat these as a trend, not an audit.)

## What is left for later slices

- **Tools 15** (probed in slice 25/26, with conversion
  notes in the slice-25 handoff): browser `_MAX_BODY`,
  captcha `_MAX_POLLS`, code_graph `_MAX_PARSE_BYTES`, web
  `_DISCOVERY_MAX_CANDIDATES`, a2a_client
  `DEFAULT_MAX_PAYLOAD_BYTES` / `DEFAULT_MAX_AGENTS`,
  archive `DEFAULT_MAX_SEND_FILES`, mcp_client
  `DEFAULT_MAX_PAYLOAD_BYTES`, trace_view
  `DEFAULT_MAX_SPANS`, vision `DEFAULT_MAX_DIMENSION` /
  `DEFAULT_MAX_IMAGE_BYTES`, speedtest `DESKTOP_MAX_BYTES` /
  `PHONE_MAX_BYTES` / `HISTORY_MAX_DAYS` /
  `HISTORY_MAX_ROWS`.
- **Social personal-cache byte caps 3**: `SAVED_MAX_BYTES` /
  `ORIGINALS_MAX_BYTES` / `MEDIA_CACHE_MAX_BYTES` (512 MiB
  each, `nomorals/social/personal.py`) — eviction guards
  needed; the media-cache call goes through
  `core/diskspace.evict_cache_dir(cap_bytes=...)`, where 0
  evicts ALL files, so the guard belongs at the call site
  (or in `evict_cache_dir` itself; the other caller is
  `typography/cache.py:97`).
- **Agents union-scan remainder (77 enforced)** — mostly
  infix names, timeouts and thresholds; needs its own census.
- **3s/singletons and legacy constants** from the slice-19
  scan (148 legacy; media 57, games 21 dominate) and **inline
  literals** (`[:N]` etc.) still not exhaustively scanned.
- `NM_DECODER_MAX_DECOMPRESSED_BYTES` (the decoder's
  owner-ceiling env knob, unregistered — check/register).
- Behavioural coverage gaps, honestly noted: map
  zoom/gazetteer/overlay/render/routing geometry, digest
  sections, growth clusters, real-estate index, party
  streaks, decoder spooling, pipe bytes, HTTP body reads,
  beats BPM, X video seconds, critique deque maxlen,
  platform download cap, g2p decode steps, descriptor item
  count, source-registry eviction, font preview
  concurrency, matchmaking RD growth, film moments, manager
  core-block setting, specialist feature refusal and
  guardrail output truncation are covered by the registry /
  env→constant probe and the guard code, not by a full
  behavioural test.

## Tests

New: `tests/test_caps_slice26.py` — **27 tests** (registry
totals, per-spec registration with defaults/area/protective/
owner module for all 62, `_ENV_MAP` coverage for all 62,
owner-module coverage, `cap_value` resolution for all 62,
env→module-constant in a fresh interpreter for all 62 at
probe value and at 0, 0-lifts-the-limit behavioural probes
for the maps style layer at zero zoom, geojson walk caps,
inference-jobs max attempts, ambiguous recent plays, radio
search, shows resolvers, arena scan + pattern, mastery
score cap, relay accept-fail, burn-note seal + burn log,
proactive surface, prompt-compiler demo selection + clip,
guardrail recent ring, decoder materialize resolver,
failure-registry status limit, DJ taste weights,
composition html layer, and the exclusion list — 34 entries
in `EXCLUDED_HARDCODED` plus the separately-asserted spawn
entry — both halves asserted).

Updated: totals + `EXPECTED_AREAS` in
`tests/test_caps_slice13.py`, `tests/test_caps_slice19.py`
(also the caps-view counts), `tests/test_caps_slice20.py`,
`tests/test_caps_slice21.py`, `tests/test_caps_slice22.py`,
`tests/test_caps_slice23.py` (also dropped the two stale
exclusion entries this slice converted),
`tests/test_caps_slice24.py`, `tests/test_caps_slice25.py`.

Cap suites (pytest under `~/.venv-s10/bin/python`, 10 files:
slice6/13/19/20/21/22/23/24/25/26):
- Clean baseline, pristine base worktree at 3c6e05d (9 files):
  **301 passed, 0 failed.**
- Branch: **328 passed, 0 failed** (301 + 27 new slice-26
  tests). Slice 19's guard test stays green.

Wide suites (75 files touching the converted modules, run under
`~/.venv-s10/bin/python`, 1,973 tests collected, split into 3
chunks because the single 75-file run crashed at ~50% with
`lost sys.stderr`, and a first chunk-01 attempt died mid-flight
on a VM restart — the chunked reruns are the ones counted):
- Branch: **1,875 passed, 25 skipped, 73 failed.**
- Clean base (same 75 files, pristine 3c6e05d): **1,875 passed,
  25 skipped, 73 failed — the identical 73 failures.** Slice
  26 introduces zero regressions in this set. The 73 are
  pre-existing (e.g. the group-real-estate handler tests, the
  decoder-rework disk-streaming tests, the deadthings music
  party battery, the download-scenario battery, the
  film-sources / memory-manager store-cap tests, the llm
  router chain tests, the layering import-freeze tests).
- One failure differed on the first branch chunk-00 run:
  `test_first_attempt_over_cap_is_the_shipped_refusal`
  pinned the old 0-means-refuse reading of
  `MAX_CORRIDOR_TILES`; updated to pin the new 0 = unlimited
  semantics (`test_zero_cap_means_unlimited_routing` in
  `tests/test_d1921m13_corridor_ladder.py`), and the chunk-00
  rerun matches base exactly (640 passed, 22 skipped, 8
  failed on both).

## Boot probe

Isolated `NM_HOME=/tmp/nm_home_s26`, `python -m nomorals core
caps`: exit 0 in ~10 s, header `caps: 719 · unlimited: 209 ·
protective: 203`; `--json` confirms the same counts and that
the new keys are present (e.g. `NM_MAPS_COORDS_MAX_ZOOM`,
`NM_COMMUNITY_DIGEST_LIMIT`, `NM_GAMES_FILM_MAX_MOMENTS`,
`NM_PROMPT_MAX_DEMOS`, `NM_MEMORY_PROACTIVE_LIMIT`,
`NM_MEDIA_PHOTO_MAX_ITEMS`). Only stderr is the pre-existing
mock-provider warning (no provider configured in the
isolated home). No full boot was run, so "Devon: ready" is
**not** claimed.
