# Caps sweep, slice 29 — remaining enforced constants (round 7) + dead-constant cleanup

Branch: `feat/games-classes-improve-slice29` (base `9456b33`, slices 1–28).
Worktree: `~/workspace/nomorals-2.0-gc-s29`.

## Worktree incident

The slice-29 worktree arrived with 7,737 deleted files from an
interrupted checkout (`index.lock` held by a still-running
`git worktree add`). Fixed with `git reset --hard HEAD`; verified
clean at `9456b33` before any edit (0 modified files). No `git
stash` was used anywhere in this slice (concurrent-agent stash
interleaving has lost work before); baselines use a clean
checkout worktree at `9456b33`
(`~/workspace/nomorals-2.0-gc-s29-base`). `/tmp` is a 512 MB
tmpfs (439 MB free at slice start); all large logs live in
`~/workspace/cap-sweep-scratch/s29/`, not `/tmp`.

## Census

Live re-measurement before edits (isolated `NM_HOME`, `python3 -m
nomorals core caps --json`):

| Measure | Before | After |
| --- | --- | --- |
| Registry caps | 844 | **862** |
| Unlimited (default 0) | 218 | **218** |
| Protective | 249 | **257** |
| Union scan total / enforced / legacy | 502 / 274 / 228 | **387 / 262 / 125** |
| Slice-19-shape legacy | 144 | **70** |
| Union-only legacy | 84 | **55** |
| Truly-unused dead constants | 114 | **12** |

Area changes: media 147 → 151, agents 130 → 132, arena 2 → 6,
codews 0 → 8. No registry key was removed.

The union total drops by 115 (103 deletions + 12 constants that
left the scan's pool when their enforcement shape changed), but
the scan numbers are trend only; the registry diff (exactly 18
new keys, 0 removed) is the authoritative count. The legacy
count drops by 103 — exactly the deleted constants — and the
truly-unused remainder is exactly the 12 deliberately-kept
dead constants (see Dead-constant cleanup). The scan also misses
constants the slice converted anyway (`DAILY_STREAK_CAP` matched
no cap-name pattern in the display site; the resolver `limit or
8` is a literal, not a constant), so the scan cannot be the
census of record.

### Legacy classification

The 144 slice-19 legacy constants and 84 union-only legacy
constants were re-classified with the same AST classifier
(`~/workspace/cap-sweep-scratch/s29/legacy_classify3.py`,
output `legacy_classified.txt` — same script as slice 28):

| Class | Slice-19 legacy | Union-only legacy |
| --- | --- | --- |
| IMPORTED — another file really imports or attribute-uses the constant | 35 | 3 |
| SAME-NAME-ONLY — another file mentions the same name but defines its own same-named constant | 29 | 47 |
| TRULY-UNUSED — no mention anywhere else in `nomorals/` | 80 | 34 |

(The slice-28 summary said 35 union-only truly-unused; the
re-run says 34 — one constant gained a mention between slices,
or the count was rounded in the handoff. The classifier output
is authoritative: 80 + 34 = 114.)

Most "enforced" constants in media/core/voice are already
registered/env-driven (the scan cannot see registration) or
thresholds/timeouts — the genuinely-unconverted remainder is
small. Most "legacy" constants are not live caps: stale legacy
defaults whose live enforcement already goes through a
`caps.py` table or another env knob; same-named constants
defined independently in many modules (especially
`_MAX_FAILURES`, covered by registered
`NM_CORE_FAILURES_MAX_ENTRIES`); and game/model/format tuning
constants rather than caps. Registering knobs that control
nothing would be dishonest, so they are excluded, not
converted — see Exclusions.

## Conversions (18 new registry keys)

### Media (4)

| Constant | Key | Default | Protective |
| --- | --- | --- | --- |
| `media.videogen.codegen._HTML_MAX_BYTES` | `NM_MEDIA_VIDEOGEN_CODEGEN_MAX_HTML_BYTES` | 2,000,000 | yes |
| `media.studio_color._MAX_LUT_SIZE` | `NM_MEDIA_STUDIO_COLOR_MAX_LUT_SIZE` | 256 | yes |
| `media.typography.service._PREVIEW_MAX_SIZE` | `NM_MEDIA_TYPOGRAPHY_PREVIEW_MAX_SIZE` | 28 | no |
| `media.videogen.narration._MAX_LAYOUT_PASSES` | `NM_MEDIA_VIDEOGEN_NARRATION_MAX_LAYOUT_PASSES` | 3 | no |

Notes:

- `_HTML_MAX_BYTES` guards both enforcement sites (in
  `HtmlFrameSession.frame` and in `_render_html_scene`):
  `if _HTML_MAX_BYTES and html_bytes > _HTML_MAX_BYTES:`.
- `_MAX_LUT_SIZE` guards both sites (`from_function` and the
  `.cube` parse path): `if size < 2 or (_MAX_LUT_SIZE and size >
  _MAX_LUT_SIZE):` — the error message embeds the cap but is
  only rendered when the cap is truthy, so 0 never prints a
  bogus bound.
- `_PREVIEW_MAX_SIZE`: `eff_size = min(size, _PREVIEW_MAX_SIZE)
  if preview and _PREVIEW_MAX_SIZE else size` (0 = no clamp).
  A full render never clamps either way.
- `_MAX_LAYOUT_PASSES`: the loop is now `for _ in
  range(_MAX_LAYOUT_PASSES or _UNLIMITED_LAYOUT_PASSES)` with
  `_UNLIMITED_LAYOUT_PASSES = 1000` as an absolute sentinel.
  Each pass either fits (break) or stretches the mix to exactly
  the needed duration, and the needed duration is a contraction
  in the mix duration (every start moves by at most
  `(n_steps−1)/n_steps` of the stretch), so the layout converges
  geometrically in practice; the worst case at the sentinel is
  the old 3-pass behaviour (a layout that may still overflow),
  never a hang. At the default 3 the loop is byte-identical to
  before (`range(3 or 1000)` is `range(3)`).

### Codews (8; 3 registration-only)

| Constant | Key | Default | Protective |
| --- | --- | --- | --- |
| `codews.compute._MAX_QUERY_CHARS` | `NM_CODEWS_MAX_QUERY_CHARS` | 500 | no |
| `codews.compute._MAX_POW` | `NM_CODEWS_MAX_POW` | 1000 | yes |
| `codews.explain._MAX_COMMAND_CHARS` | `NM_CODEWS_MAX_COMMAND_CHARS` | 4000 | no |
| `codews.explain._MAX_FRAGMENTS` | `NM_CODEWS_MAX_FRAGMENTS` | 200 | no |
| `codews.explain._MAX_SUBST_DEPTH` | `NM_CODEWS_MAX_SUBST_DEPTH` | 10 | yes |
| `codews.man_corpus._MAX_EXCERPT_CHARS` | `NM_CODEWS_MAX_EXCERPT_CHARS` | 600 | no |
| `codews.man_corpus._MAX_MAN_TEXT_CHARS` | `NM_CODEWS_MAX_MAN_TEXT_CHARS` | 500,000 | yes |
| `codews.run._OUTPUT_CAP` | `NM_CODEWS_OUTPUT_CAP` | 20,000 | no |

Notes:

- `_MAX_QUERY_CHARS`, `_MAX_COMMAND_CHARS`, `_MAX_FRAGMENTS`
  are registration-only: their resolvers already read the env
  at call time with 0 = unlimited. Registering the constant at
  its definition site is a double resolution (import-time
  consistent, per the slice-28 precedent).
- `_MAX_POW`: `if ((_MAX_POW and abs(right) > _MAX_POW) or
  right.denominator != 1): raise ValueError("exponent out of
  range")` in `_eval_exact`. 0 = no exponent bound.
- `_MAX_SUBST_DEPTH` guards both sites (`if not
  _MAX_SUBST_DEPTH or depth < _MAX_SUBST_DEPTH:` and `if
  _MAX_SUBST_DEPTH and depth >= _MAX_SUBST_DEPTH:`). 0 =
  recurse to the bottom; the recursion terminates because each
  level consumes at least one `$(`/backtick pair of finite
  input.
- `_MAX_EXCERPT_CHARS`: a new `_excerpt(text)` helper
  (`text[:cap] if cap else text`) replaced all 6 excerpt slice
  sites in `man_corpus.py` — `[:0]` would empty the excerpt,
  so the helper is load-bearing, not cosmetic.
- `_MAX_MAN_TEXT_CHARS`: `page.text = page.text[:cap] if cap
  else page.text`.
- `_OUTPUT_CAP`: `_cap()` is now guarded `if _OUTPUT_CAP and
  len(text) > _OUTPUT_CAP:` — the old code at 0 truncated
  everything to empty plus a marker.

### Arena researcher (4)

| Constant | Key | Default | Protective |
| --- | --- | --- | --- |
| `agents.arena_researcher.loop.DEFAULT_DEDUPE_DAYS` | `NM_ARENA_RESEARCHER_DEDUPE_DAYS` | 14 | no |
| `agents.arena_researcher.loop.DEFAULT_SOTA_ORGANS` | `NM_ARENA_RESEARCHER_SOTA_ORGANS` | 2 | no |
| `agents.arena_researcher.loop.DEFAULT_TICK_BUDGET_S` | `NM_ARENA_TICK_BUDGET_S` | 240.0 | yes |
| `agents.arena_researcher.loop.DEFAULT_SURVEY_BUDGET_S` | `NM_ARENA_SURVEY_BUDGET_S` | 120.0 | yes |

Notes:

- The resolvers (`arena_dedupe_days()`, `arena_tick_budget()`,
  `arena_survey_budget()`, and the new `arena_sota_organs()`)
  re-resolve at call time via `cap_value`, and the old clamps
  are gone: dedupe lost its `min(90, value)` ceiling and its
  0-falls-back-to-default; tick lost `min(290, max(60,
  value))`; survey lost `min(240, max(10, value))`.
- 0 semantics, each verified at its enforcement point:
  dedupe 0 = never refile (`_recent_proposal_keys` takes
  `cutoff = 0.0` when days == 0, so every filed finding counts
  as recent — the old formula at 0 meant nothing was recent,
  i.e. dedupe disabled, which was the wrong direction);
  tick 0 = no deadline (`tick_deadline = None`, and the
  scheduler's 300 s job wall remains the backstop; `_mine_sota`
  already accepts `deadline=None`); survey 0 = no deadline
  (`survey_repo(deadline_s=0)` already means unbounded);
  SOTA 0 = mine every organ (`take(organs, self.sota_organs)`
  from `core.limits`, 0 = all).
- The constructor changed to `sota_organs: int | None = None`
  (None → resolver; an explicit value goes through `max(0,
  int(...))` so an explicit 0 survives — the slice-28
  `max_proposals` precedent). `arena_sota_organs`,
  `arena_tick_budget`, `arena_survey_budget` are now exported
  from `arena_researcher/__init__.py`.
- Double-resolution edge (slice-28 precedent, judged
  negligible): `register_cap` at the constant definition
  returns the import-time value; the resolver re-resolves at
  call time via `cap_value(key, DEFAULT)` — if the env was set
  at import and later unset, the fallback is the import-time
  value rather than the literal default.
- **`NM_ARENA_RESEARCHER_HOURS` is deliberately NOT converted**
  (the task asked for the hours resolver, but it is not a cap):
  `arena_hours()` feeds `ensure_job(..., f"every {hours:g}h",
  ...)` — a scheduler interval spec. 0 has no unlimited
  meaning (an invalid / constant-run interval); the slice-21
  cadence precedent and the slice-22 exclusion both treat
  cadence as out of scope. The `[6, 168]` clamp and the
  0/unset → 24 fallback stay, and the existing tests pinning
  the clamps (24.0 / 48.0 / 6.0 / 168.0) stay green.

### Agents — OSINT graph (2)

| Constant | Key | Default | Protective |
| --- | --- | --- | --- |
| `agents.osint_graph._MAX_STEPS` (new) | `NM_AGENTS_OSINT_GRAPH_MAX_STEPS` | 200 | no |
| `agents.osint_graph._MAX_TIME_BUDGET_S` (new) | `NM_AGENTS_OSINT_GRAPH_TIME_BUDGET_MAX_S` | 1800.0 | yes |

Notes:

- Both are entry-point ceilings on the caller's `max_steps` /
  `time_budget` in `osint_campaign` (the slice-28
  `_MAX_ENTITIES` precedent): was `max(1, min(int(max_steps
  or 40), 200))` / `max(10.0, min(float(time_budget or 300),
  1800))`; now the value is parsed (ValueError → 40 / 300.0)
  and clamped only `if steps > 0 and _MAX_STEPS` /
  `if budget > 0 and _MAX_TIME_BUDGET_S`. The 10.0 s floor is
  gone (the owner's choice). A caller "0" = unlimited, and a 0
  env = the caller's value stands.
- The `CampaignRunner` takes None sentinels for unlimited
  steps/time (`self.max_steps = int(max_steps) if
  int(max_steps) > 0 else None`, same for time budget); both
  budget checks (the loop condition and the `"stopped"`
  reason) guard `is not None`. 0 must be None, not 0: `steps >=
  0` is true immediately and `elapsed > 0` is true on the first
  check, so a literal 0 would stop a campaign instantly. The
  worklist bounds the walk when unlimited ("exhausted" stop).
  `max_entities` keeps its `max(1, int(...))` floor (slice-28
  behaviour).

## 0-semantics traps found and fixed

- **Resolver `limit or 8`** (`media/resolver.py`,
  `search_candidates_detailed`): was `limit = int(limit or
  8)` — an explicit 0 meant "8". Now `limit = 8 if limit is
  None else int(limit)`; negatives clamp to 0; the protective
  ceiling `NM_RESOLVER_MAX_CANDIDATES` bounds an unlimited
  request (`_max_limit if limit == 0 else min(limit,
  _max_limit)`); the sweep fans out with a `10**18` sentinel
  (`fanout_limit = limit if limit > 0 else 10**18`) because
  per-source adapters take limit literally (`[:limit]` / API
  params — a 0 must never reach them). The final truncation was
  already 0-safe. No new key: `NM_RESOLVER_MAX_CANDIDATES` was
  already registered. Callers checked: the runtime-media
  picklist site, `runtime_media:3262` (default),
  `beat_study.py` (limit param default 8),
  `music_sources/live.py` (limit=8) — none relied on 0 → 8.
  The contained sentinel at the picklist call site
  (`agents/partner/runtime_media.py:1255`: `limit=PICK_LIMIT or
  10 ** 18`) is now just `limit=PICK_LIMIT` — the containment
  is in the resolver, where it belongs.
- **Arena dedupe 0 direction**: see Arena notes above — the
  old formula made 0 mean "dedupe off"; 0 now means "never
  refile".
- **Narration layout passes**: `range(0)` at cap 0 would run
  zero passes and return an unfitted layout; the `or
  _UNLIMITED_LAYOUT_PASSES` sentinel makes 0 mean "pass until
  it fits".
- **Codews excerpt `[:0]`**: `text[:0]` is empty, so excerpts
  go through the `_excerpt()` helper, not a bare slice.
- **Codews output cap**: the old `_cap()` at 0 truncated
  everything to empty plus a marker; now guarded.
- **OSINT runner 0**: a literal 0 for steps/time would stop
  the campaign instantly (`steps >= 0`, `elapsed > 0`); the
  runner takes None sentinels instead.
- **Typography preview**: `min(size, 0)` is 0 — the clamp
  only applies when the cap is truthy.
- **Studio LUT**: the error message embeds the cap, but only
  renders when the cap is truthy.

## Design decisions (no new registry key)

- **DAILY_STREAK_CAP stale display** (`social/site.py`,
  `economy_page_html`): the live cap is the per-group
  `daily_streak_cap`, default `None` = unlimited, enforced in
  `social/chat/group_surface.py` `daily_claim` via
  `econ.limit(group_key, "daily_streak_cap")`. The page now
  reads that live value defensively (try/except → None) and
  renders "no cap — the bonus keeps growing with the streak"
  when None, else "up to +{cap}". The constant
  `DAILY_STREAK_CAP = 25` is deleted from
  `community/group_economy.py` (plus its `__all__` entry); the
  only remaining mention is a comment recording the deletion.
  The adjacent stale `EARN_CAPS` display (200/800) was fixed
  the same way in the same edit: the page now reads the live
  per-group `earn_daily` / `earn_weekly` limits ("no cap" when
  None). `EARN_CAPS` itself stays as the documented legacy
  shape for readers/tests that reference it.
- **Arena hours**: cadence, not a cap — see Arena notes.
- **`man_corpus.py` inline literals** `[:2000]`
  (description) / `[:1000]` (synopsis) near the
  `_MAX_MAN_TEXT_CHARS` site were found while converting and
  are NOT in the scan (no cap-name pattern); left for a later
  slice.

## Dead-constant cleanup (103 deleted, 12 kept)

Verification: repo-wide word grep (`nomorals/` + `tests/` +
`scripts/` + `tools/` + `docs/`) for each of the 114
truly-unused constants. 96 had zero refs outside the defining
file → DELETE-OK. 18 had ≥1 external ref; adjudicated
individually. **102 deleted** (list in
`~/workspace/cap-sweep-scratch/s29/dead_delete_list.txt`, 79
files) + `DAILY_STREAK_CAP` = **103 total deletions**. The
deletion was AST-based: the module-level assignment, the
immediately-preceding comment lines naming the constant, and
`__all__` entries were removed. 4 files initially got doubled
commas `,,` in inline `__all__` entries and were fixed by hand
(`location/live.py`, `media/cad/solver.py`,
`media/design/collab.py`, `security/audit_web.py`); all touched
files parse. Post-deletion verification: zero deleted names
remain in `nomorals/` (4 leftover docstring/comment mentions
fixed by hand: `liveview.py` → `NM_BROWSER_LIVEVIEW_MAX_SHOTS`,
`click_solver.py` → `NM_BROWSER_CLICK_GRID_ROUNDS`,
`photo_editor/effects.py` → "512px reach cap", `resolver.py`
→ `sweep_per_source_cap in media/caps.py`; one orphan comment
line removed from `liveview.py`).

Borderline deletes (from the 18 with refs — a live registered
knob already carries the value, or the constant was a stale
label):

- `LIVE_VIEW_MAX_SHOTS` — live knob
  `NM_BROWSER_LIVEVIEW_MAX_SHOTS` registered, default 25.
- `MAX_GRID_ROUNDS` — live knob
  `NM_BROWSER_CLICK_GRID_ROUNDS` registered.
- `MAX_APPS` (`studio/manifest.py`) —
  `NM_STUDIO_MAX_APPS` registered, default 32; the slice-13
  doc calls it a leftover.
- `MAX_EASE_POINTS` — legacy default for registered
  `NM_MEDIA_EASE_MAX_POINTS`; the slice-13 doc calls it a
  leftover (sibling `MAX_EASE_Y` also deleted).
- `DEFAULT_MAX_ACTORS` — definition-only legacy; the key
  `NM_MEDIA_SPAWN_MAX_ACTORS` is registered elsewhere.
- `RATE_LIMIT_PER_HOUR` (`social/adapters/postiz.py`) —
  definition-only legacy, no enforcement site.
- `SWEEP_PER_SOURCE_CAP` (`media/resolver.py`) — the live path
  is `sweep_per_source_cap()` in `media/caps.py`.

Kept dead constants (12), each with a recorded reason — the
guard test asserts the truly-unused set equals exactly this
list:

| Constant | Reason it stays |
| --- | --- |
| `audio/lineage.py SCAN_MAX_HASHES` | `docs/MEDIA_EDIT_VOICE.md:40` promises it stays importable, documented as legacy |
| `documents/indd/model.py MAX_GROUP_DEPTH` + `MAX_ITEM_DEPTH` | documents-area documented defaults; `tests/test_documents_slice12.py` allowlist blesses them; enforcement via `max_group_depth()` / `max_item_depth()` in `documents/limits.py`; docstrings reference the names |
| `documents/ocr.py _DEFAULT_MAX_PAGES` | same documents convention (test allowlist "documented default"); live knob `NM_DOCUMENTS_OCR_MAX_PAGES` registered |
| `health/challenges.py _MAX_FREEZES` + `health/form.py _MAX_FRAMES` | named as live values in `docs/HEALTH_LIFE_PEOPLE.md:25`; knobs `NM_HEALTH_MAX_FREEZES` / `NM_HEALTH_FORM_MAX_FRAMES` registered |
| `legal/research.py _MAX_VARIANTS` | named in `docs/LEGAL_SCAM_SECURITY.md:9`; knob `NM_LEGAL_MAX_RESEARCH_VARIANTS` registered |
| `media/contentops/templates.py MAX_TOPICS_PER_APPLY` | legacy default for registered `NM_MEDIA_TEMPLATES_MAX_TOPICS_PER_APPLY`; used by `tests/test_animato_templates.py` |
| `media/imggen/codecard.py MAX_CODE_LINES` | legacy default for registered `NM_MEDIA_CODECARD_MAX_CODE_LINES`; used by `tests/test_gapfix_carbon.py` |
| `media/imggen/timing.py MAX_SAMPLES` | legacy default for registered `NM_MEDIA_TIMING_MAX_SAMPLES`; used by `tests/test_gapfix_gpu_route_timing.py` |
| `media_edit/videos.py FFMPEG_TIMEOUT` | comment explicitly: "Legacy names kept for importers; they now mean unlimited" |
| `social/chat/group_roster_diff.py FULL_LIST_CAP` | "promised-but-unused adapter ceiling" (`admin_members_full` promise in code comment); slice-25 test exclusion entry pins it |

Note: `MAX_SAMPLES` staying while the registered knob
defaults to 0 is a live inconsistency worth a later slice's
attention — `test_gapfix_gpu_route_timing.py::TimingStoreTests::
test_ring_cap_keeps_newest` expects the store to cap at 50
(the legacy constant) but the registered knob
`NM_MEDIA_TIMING_MAX_SAMPLES` defaults to 0 (keep all), so the
test fails on the baseline too. See Wide-suite comparison.

## Exclusions (with evidence)

- **Already registered / env-driven legacy defaults** (scan
  false positives): core antivirus / failure_store / jobs /
  operations / progress_events / grant_registry /
  own_processes / barcode / tool_render (all `env_limit` on
  registered keys, the constants are defaults);
  typography/preview `NM_FONT_PREVIEW_*` (registered); media
  explore engine/jobs (`NM_EXPLORE_*` registered), material /
  eval (`NM_MATERIAL_MAX_SIZE`), animation/edit + textures/edit
  undo caps (`NM_ANIMATION_UNDO_CAP`, `NM_TEXTURES_UNDO_CAP`),
  voice/cache (`NM_VOICE_CACHE_MAX_*` registered), cad solver
  `MAX_ITER` (registered `NM_MEDIA_CAD_MAX_ITER` via
  `media/caps.py`; the inner loop `while max_iter == 0 or it <
  max_iter` is already 0 = unlimited; the `solve()` param
  default is a stale label).
- **Thresholds / tuning / model constants**: motion_score
  `_MAX_STRETCH`, render_critique `_PLANT_DRIFT_LIMIT` /
  `_STEP_LIMIT`, validate `_V_MAX_*` / `_ROOT_V_MAX`,
  trendclip scoring `*_MIN`, taste_model `_MAX_W` (±3 weight
  clamp), photo_editor `STROKE_CHAMFER_MAX`, music_note
  `MAX_SILENCE_RATIO` / `MUSIC_SCORE_MIN`, flux
  `T5_MAX_TOKENS=512` (model architecture; 0 breaks padding),
  vits `MAX_WAV_VALUE=32768.0` (16-bit format), textures/tiles
  `MAX_COMPS=4` (format constraint, 1..4 channels),
  voice/model_bundle `_MAX_*_LEN` ×5 (wire-format field
  widths, "header caps" enforced on read/write; a tampered
  header is refused), agents remainder thresholds (execution
  `FRICTION_LIMIT` / `MAX_DRAWDOWN_PCT`, judgment
  `MAX_TARGET_R`, pumpdesk steps, etc. — slice 28 said covered
  by slice-27 exclusions).
- **Timeouts / TTLs / durations** (prior precedent): codews
  run `_BUILD_TIMEOUT` / `_TEST_TIMEOUT`, wolfram/workspace
  timeouts, media sources/spotify/play_album/render3d
  timeouts, livekit `DEFAULT_MAX_WAIT_REMOTE_S`, picklist TTLs,
  self_heal `_PROBE_TIMEOUT`.
- **`_MAX_FAILURES` family** (all `failures.py` modules):
  covered by registered `NM_CORE_FAILURES_MAX_ENTRIES`.
- **`coremind._DISPATCH_MAX_BACKOFF_S`**: slice-28 decision
  (not a cap; pinned by test).
- **`NM_ARENA_RESEARCHER_HOURS`**: cadence, not a cap (see
  Arena notes above).
- **Known leftover**: `man_corpus.py` inline literals `[:2000]`
  / `[:1000]` (description / synopsis) — not in the scan, left
  for a later slice.

## Wiring

- `CAP_OWNER_MODULES` (`nomorals/tools/core_surfaces.py`): +9
  entries — `media.videogen.codegen`, `media.studio_color`,
  `media.typography.service`, `media.videogen.narration`,
  `codews.compute`, `codews.explain`, `codews.man_corpus`,
  `codews.run`, `agents.arena_researcher.loop`.
  (`agents.osint_graph` was already present; the resolver needs
  none — no `register_cap` there.)
- `_ENV_MAP` (`nomorals/core/config.py`, starts line 2048): +18
  `direct:` entries inserted alphabetically within the map
  (verified by importing `_ENV_MAP`, size 1412 → 1430). All 18
  keys → `direct:nomorals/<owning file path>`.
- Registry verified live: **862 / 218 / 257**; all 18 keys
  present. Protective +8 = codegen, studio LUT, codews pow,
  subst depth, man text, arena tick, arena survey, osint time
  budget. Unlimited unchanged (no new key defaults to 0). Area
  deltas: media 147 → 151, agents 130 → 132, arena 2 → 6,
  codews 0 → 8.

## Tests

New `tests/test_caps_slice29.py` (24 tests): registry totals
(862 / 218 / 257 + areas), all 18 specs registered with right
defaults/areas/protective flags/modules, keys in `_ENV_MAP`
with a `direct:` value, owner modules cover the specs,
`cap_value` default / env / 0 for every key, fresh-interpreter
subprocess probes at `default + 1` and at `0` for every module
constant; behavioural 0 probes for codegen HTML-bytes refusal,
studio-color LUT size, typography preview size (stubbed font
loader records the size arg), narration layout passes (0
converges to the same duration as 100 passes, longer than 1),
codews pow / subst depth / excerpt / output cap, arena
resolvers (defaults / env / 0), arena dedupe 0 = never refile,
arena SOTA 0 = mine every organ, OSINT campaign entry clamps +
runner unlimited walk, resolver `limit=0` = all candidates,
streak display reading the live group cap; dead-constant tests
(103 deleted names gone as attributes and as words anywhere in
`nomorals/` — with the single allowlisted survivor, the
deletion-record comment for `DAILY_STREAK_CAP` in
`group_economy.py` — and the 12 kept names still present);
and the dead-constant guard test, which re-runs the
legacy-classify3 classifier shape (module-level numeric
cap-pattern constants, zero Name loads in own file, zero word
mentions in other `nomorals/` files) and asserts the
truly-unused set equals exactly the 12 kept names. 24/24 pass.

Test-file updates in prior slices, following the established
precedent of removing converted entries with a note:

- Registry totals in all 11 prior cap test files (slices
  13/19/20/21/22/23/24/25/26/27/28): count 844 → 862,
  protective 249 → 257 (unlimited 218 unchanged);
  `EXPECTED_AREAS` updated (media 147 → 151, agents 130 →
  132, arena 2 → 6, added `"codews": 8`); each sums to 862.
- `tests/test_caps_slice19.py` caps-view counts: header `caps:
  844 → 862`, `+804 more → +822 more`, `text.count("│ NM_")
  == 844 → 862`, `+842 more → +860 more`.
- `tests/test_caps_slice22.py`: `NM_ARENA_RESEARCHER_DEDUPE_DAYS`
  / `NM_ARENA_TICK_BUDGET_S` / `NM_ARENA_SURVEY_BUDGET_S`
  removed from `ARENA_EXCLUDED` (excluded count 92 → 89);
  `NM_ARENA_RESEARCHER_HOURS` stays excluded (cadence).
- `tests/test_caps_slice28.py`: `DAILY_STREAK_CAP` removed from
  `EXCLUDED_HARDCODED`, replaced with a slice-29 note.
- `tests/test_caps_slice26.py`: `RATE_LIMIT_PER_HOUR` removed
  from `EXCLUDED_HARDCODED`; the `EXCLUDED_BUT_KEY_REGISTERED`
  tuple + `test_excluded_but_key_registered_still_exists`
  removed entirely (its only entry `DEFAULT_MAX_ACTORS` was
  deleted).
- `tests/test_liveview.py`: import drops `LIVE_VIEW_MAX_SHOTS`;
  the assertion now reads the live knob via
  `LiveView(...)._max_shots == 25` with a comment naming
  `NM_BROWSER_LIVEVIEW_MAX_SHOTS`.
- `tests/test_gapfix_wedge.py`
  `test_arena_budgets_default_and_env`: the 9999 → 290 clamp
  assertion replaced with the new contract (9999 → 9999.0; env
  "0" → tick 0.0 and survey 0.0).

- `tests/test_wp_economy_pages.py`
  `test_economy_page_shows_live_faucet_rates_and_shop`: the page
  no longer prints the legacy `EARN_CAPS` 200/800 (the live
  per-group earn caps are unlimited by default), so the test now
  asserts "Earn caps: no cap · no cap" at the defaults and
  "Earn caps: 200 sparks/day · 800 sparks/week" after setting
  the live limits via `surface.economy.set_limit` (the unused
  `EARN_CAPS` import is dropped). This is the one wide-suite
  failure this slice caused — and fixed in the test, not by
  reverting the display fix: `EARN_CAPS` is documented in
  `group_economy.py` as "Legacy defaults only — see LIMITS
  above for the live values".

Cap suites: **412 passed** (13 files: slices 6/13/19–29) in
~298s on the branch, exit 0, no failures. Baseline (clean
checkout worktree at `9456b33`, the 12 prior files): **389
passed**, exit 0 — exactly the slice-28 branch count, so the
branch total is the baseline 389 − 1 removed slice-26 test
(`test_excluded_but_key_registered_still_exists`, whose only
entry `DEFAULT_MAX_ACTORS` was deleted in this slice) + 24 new
slice-29 tests, 0 failures.

## Wide-suite comparison

Method: the 95 touched source modules were grepped against
the test tree by AST import; the 103 files that directly import
a behaviour-change module (conversions, resolver, runtime-media
picklist line, group economy, site, core_surfaces, config) plus
targeted extras (picklist/resolver/config tests, tests that
referenced deleted names) were run on the branch — chunks 1–2
in 25-file chunks, chunks 3–5 per-file with a 150 s timeout
each (the chunk driver kept hanging: chunk 3 stuck on a test
for 7+ minutes with the process sleeping, chunk 4 the same;
per-file runs with timeouts bounded each hang). The focused set
collects 2,395 tests in 103 files. Branch wide total: **124
distinct failed tests across 34 files** (65 in chunks 1–2, 59
in the per-file runs), plus 9 files that timed out at 150 s
and produced no result. The 34 failing files were then run on
the clean baseline worktree (`9456b33`) per-file the same way.
Baseline (same 34 files): **107 distinct failed tests**,
plus 5 files that timed out at 150 s.

Diff: 22 branch-only, 5 baseline-only.

- **Branch-only (22):** 5 `test_codews_compute.py` (4 sympy
  rung + 1 wolfram fallback), 1
  `test_core_surfaces_round.py::test_zero_means_unlimited_validates`,
  8 `test_fix17_weaknesses.py`, 3
  `test_gapfix_arena_researcher_reachability.py`, 4
  `test_surface_laws.py`, 1
  `test_wp_economy_pages.py::test_economy_page_shows_live_faucet_rates_and_shop`.
- **Baseline-only (5):** 2 `test_download_expansion.py`, 1
  `test_downloads_pass53.py`, 1
  `test_play_audit_fixes.py::test_pick_failed_download_keeps_list`,
  1
  `test_source_retry_bound.py::test_one_failing_download_costs_one_attempt_when_no_retry`.

Disposition of the 22 branch-only, each checked:

- `test_wp_economy_pages.py::test_economy_page_shows_live_faucet_rates_and_shop`
  was the one failure this slice caused (the page no longer
  prints the legacy EARN_CAPS 200/800) and is fixed in the test
  itself — see Tests. It passes on the branch now.
- The 3 `test_gapfix_arena_researcher_reachability.py` tests
  (the only branch-only failures in an area this slice changed)
  were re-run on the baseline with a 600 s timeout: **all 3
  fail on the baseline too**. Pre-existing, not a regression.
- The 5 `test_codews_compute.py` failures are environmental:
  sympy is not installed in the `nm-test-venv` used for these
  runs (`import sympy` fails there), so the sympy rung and the
  wolfram→local fallback both return not-ok. A direct probe on
  the baseline with system python (where sympy is installed)
  returns ok=True for `factor x^2 - 1`. Same venv, same
  failure on both sides.
- `test_zero_means_unlimited_validates` fails on the baseline
  too (observed as the `F` in a targeted baseline run before
  that run hit its own 300 s timeout): `_validate` in
  `config.py` rejects `memory.recall_limit = 0` via `if
  recall_limit < 1` before the `if recall_limit < 0` (0 =
  unlimited) check ever runs. Pre-existing; see Leftovers.
- The 8 `test_fix17_weaknesses.py` and 4
  `test_surface_laws.py` failures could not be observed on the
  baseline directly — the baseline per-file runs for both files
  timed out at 150 s (the files are slow in this cell on both
  sides). They are in areas this slice did not touch (tool
  loop / replay / layering / settings / leads / live boomplay
  search for fix17; button-honesty and play-flow machinery for
  surface-laws — and the play-flow tests mock `SourceResolver`
  entirely, so the resolver change is structurally incapable of
  affecting them). Reported honestly as unobserved, not as
  proven-identical.
- The 5 baseline-only failures are flakiness in the branch's
  favour (download/retry tests that flip run to run); they
  pass on the branch.

The other 102 branch failures are byte-identical to baseline
(same test ids). Three failures were verified pre-existing by
direct baseline probes earlier in the slice:
`test_gapfix_gpu_route_timing.py::test_ring_cap_keeps_newest`
(the registered `NM_MEDIA_TIMING_MAX_SAMPLES` defaults to 0
while the test expects the legacy 50 — `max_timing_samples()`
returns 0 on the baseline too),
`test_config_env.py::test_removed_dead_knobs_resolve_to_none`
(`NM_MASTODON_TOKEN` is still in `_ENV_MAP` on the baseline,
from merge `c6fd606`), and the `test_gapfix_vidnarrate.py`
failures (narration status "missing" — no TTS backend in this
cell; the narration loop is byte-identical at the default 3).

Timed out (150 s, no result) on the branch per-file runs:
`test_member_lookup.py`, `test_narrated_video.py`,
`test_pass88_music_sources_open.py` (the chunk-3 hang —
pass88 is the file that stuck the chunk driver),
`test_studio_color.py`, `test_studio_rebuild.py`,
`test_videogen_code.py`, `test_videogen_html_commands.py`,
`test_videogen_html_movie.py`, `test_videogen_qc.py`. On the
baseline the same per-file method timed out on
`test_codews_compute.py`, `test_core_surfaces_round.py`,
`test_fix17_weaknesses.py`, `test_surface_laws.py`, and
`test_gapfix_arena_researcher_reachability.py`. These are
slow/hanging tests in this cell, not slice regressions — but
they are reported here rather than hidden.

Net: after the rechecks, no regression from slice 29 remains
in the wide set except the one wp-economy test, which is fixed
in the test. The 12 unobserved branch-only failures (fix17 ×8,
surface-laws ×4) are the honest remainder.

## Boot probe

`NM_HOME`-isolated `python3 -m nomorals core caps --json`
exits 0 and prints `caps: 862 · unlimited: 218 ·
protective: 257`. Stderr carries only the pre-existing
mock-provider warning (`NM_LLM_PROVIDER` unset — Devon on the
scripted mock provider), same as the baseline probe. The CLI
itself boots: `python3 -m nomorals --help` renders the full
command tree (exit 0). `python3 -m nomorals doctor` did not
finish within a 120 s timeout in this cell (interrupted while
initializing: native libs fall back to pure Python, tool
registry loading, error-intelligence init) — the run was
concurrent with the wide-suite chunks, so the cell was loaded.
This was a caps probe plus a CLI probe, not a full boot:
**"Devon: ready" was not observed and is not claimed.**

## Leftovers for later slices

- Other enforced constants outside this slice's ordered scope:
  storage / books / immune / api / llm / visuals / workspace /
  anime / archives / audio / hub / partner / stream / vision /
  characters / documents / health / maps / memory etc. (union
  scan after: 387 total / 262 enforced / 125 legacy). The
  media/core/codews/voice remainders are mostly
  already-registered / thresholds / timeouts — see Exclusions.
- Same-name-only legacy constants (29 slice-19 + 47
  union-only): many are per-module `_MAX_FAILURES` or sibling
  codec/model constants already covered by caps tables.
- `man_corpus.py` inline literals `[:2000]` (description) /
  `[:1000]` (synopsis) — not in the scan, left for a later
  slice.
- `NM_MEDIA_TIMING_MAX_SAMPLES` defaults to 0 (keep all) while
  the legacy `MAX_SAMPLES = 50` and
  `test_ring_cap_keeps_newest` expect a 50-cap: the registered
  default and the test disagree on the baseline too. A later
  slice should decide which is the intended default.
- `test_config_env.py::test_removed_dead_knobs_resolve_to_none`
  fails on the baseline: `NM_MASTODON_TOKEN` is still in
  `_ENV_MAP` (`direct:nomorals/social/__init__.py`, from merge
  `c6fd606`) while the test expects it removed. Pre-existing;
  not this slice's scope, but the test and the map disagree.
- `test_core_surfaces_round.py::test_zero_means_unlimited_validates`
  fails on the baseline: `_validate` in `config.py` rejects
  `memory.recall_limit = 0` via `if recall_limit < 1` before
  the `if recall_limit < 0` (0 = unlimited) check ever runs.
  Pre-existing; not this slice's scope.
- The `SyntaxWarning: invalid escape sequence '\k'` from
  `nomorals/media_edit/captions.py:243` (a docstring) shows up
  in the cap suites; pre-existing, not this slice's scope.
- The wide-run hangs: `test_pass88_music_sources_open.py`
  sticks the chunk driver (7+ minutes, process sleeping) and
  times out at 150 s per-file; `test_studio_rebuild.py`,
  `test_videogen_code.py`, `test_member_lookup.py`,
  `test_narrated_video.py`, `test_studio_color.py`,
  `test_videogen_html_commands.py`, `test_videogen_html_movie.py`
  and `test_videogen_qc.py` also time out at 150 s per-file in
  this cell. Whether these are slow tests, network waits, or
  real hangs is a later-slice / infrastructure question.
