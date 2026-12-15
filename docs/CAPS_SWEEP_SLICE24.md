# Caps sweep — slice 24 (round 6: hardcoded constants)

Branch: `feat/games-classes-improve-slice24` (base `968867d`, slice 23).
Registry before: **566 caps** (203 unlimited, 172 protective).
Registry after: **613 caps** (206 unlimited, 175 protective) — **+47**.

## Worktree incident (before starting)

The `nomorals-2.0-gc-s24` worktree arrived mid-checkout again:
the first `git status` showed the familiar thousands of deleted
files, staged. The setup `git worktree add` was still running
(`git reset --hard` in flight, `index.lock` held); after it
finished, `git status` was clean at `968867d` with no restore
needed. Verified clean before touching anything.

## Census (before building)

Per the census skill: slice 19's AST scan was re-run live on this
branch (module-level `MAX_*` / `*_LIMIT` / `*_CAP` / `*_TIMEOUT` /
`*_TTL` / `*_MAX` / `*_MIN` numeric assignments, including
`AnnAssign`, with a Name-use check) — **405 total, 211 enforced,
146 legacy** (slice 23 said 404 total / 255 enforced / 149 legacy;
the enforced count differs because this run's already-converted
detection flags constants that are now only defaults for
env-resolved knobs, and the legacy count differs slightly in
classification). Biggest enforced clusters: agents 24, social 25,
tools 19, media 18, research 12.

Three real caps were found by probing that the AST scan missed:
`MAX_EXTRACT_BYTES` in firmware (RHS is `1 << 30`, not a plain
numeric literal), `MAX_PER_SOURCE` in research extraction
(misflagged as already converted), and `_MAX_EXEMPLARS` in the
media explore feed (infix `*_MAX_*` name, not matching the scan
regex). A fourth missed enforcement site was found while designing
tests: `ranked = sorted(...)[:limit]` in `research/dev_answer.py`
would have returned no hits at `DEFAULT_LIMIT=0`; it now uses
`take()`.

Every converted constant was probed at its enforcement point
first. The recurring trap: a plain `items[:N]` slice returns
*nothing* when N is 0, and `items[-N:]` returns *everything*
when N is 0 — so 0 = unlimited has to be built at each site,
never assumed from the constant's name. Registration only
everywhere else; behaviour at defaults is unchanged.

## What this slice converted (47)

### Part A — 25 AGENTS caps

| knob | default | protective | enforcement point (0 = …) |
|---|---|---|---|
| `NM_AGENTS_APKFORGE_CLASS_NAMES_CAP` | 20000 | | `apkforge/dissect.py:408` (`bool(cap) and …` guard; whole census) |
| `NM_AGENTS_ARENA_RESEARCHER_MAX_RUNS` | 50 | | `arena_researcher/store.py:84,98` (`take()` on save; `if MAX_RUNS:` before `del runs[MAX_RUNS:]` — `del runs[0:]` would delete all) |
| `NM_AGENTS_BUTTON_PICKS_MAX_CHATS` | 256 | | `partner/button_picks.py:60` (passed to `OperationStore(max_slots=…)`; 0 already means unlimited there) |
| `NM_AGENTS_BUTTON_PICKS_MAX_PICKS` | 12 | | `partner/button_picks.py:75` (`take()`) |
| `NM_AGENTS_COMMAND_CLAIMS_MAX_KEYS` | 1024 | | `partner/command_claims.py:231,305` (eviction loops now `while MAX_KEYS and …` — 0 would otherwise evict everything) |
| `NM_AGENTS_OWNER_REPLIES_MAX_CHATS` | 512 | | `partner/owner_replies.py` (chat eviction guarded the same way) |
| `NM_AGENTS_OWNER_REPLIES_MAX_TARGETS` | 256 | | `partner/owner_replies.py` (per-chat target eviction guarded) |
| `NM_AGENTS_REPLY_CLAIMS_MAX_KEYS` | 1024 | | `partner/reply_claims.py` (eviction guarded) |
| `NM_AGENTS_RUNTIME_ENV_LIST_CAP` | 60 | | `partner/runtime_env.py:67,71` (`take()`; "…and N more" note guarded by cap truthiness) |
| `NM_AGENTS_RUNTIME_EXPRESSION_ADMIN_CAPTION_MAX` | 900 | | `partner/runtime_expression.py:397` (0 keeps the whole text as the caption instead of dropping every nonempty caption) |
| `NM_AGENTS_RUNTIME_FONTS_LIST_CAP` | 24 | | `partner/runtime_fonts.py` (search hits via `take()`; "first N shown" note guarded) |
| `NM_AGENTS_RUNTIME_MAKERS_BIBLE_VERSE_CAP` | 40 | | `partner/runtime_makers.py:461` (`take()`; the "…and N more verses" line disappears at 0) |
| `NM_AGENTS_PUMPDESK_BOARD_DEFAULT_LIMIT` | 10 | | `pumpdesk/board.py:82,215` (`board_rows` resolves `eff_limit = int(limit) if limit else DEFAULT_LIMIT`; a typed `limit=0` falls through to the default, only `DEFAULT_LIMIT=0` unlimits — see the nuance note below) |
| `NM_AGENTS_PUMPDESK_BOARD_MAX_LIMIT` | 50 | | `pumpdesk/board.py:119` (`parse_board_filters` clamps only when `MAX_LIMIT` is truthy; 0 = no clamp) |
| `NM_AGENTS_REVERSE_ANDROID_GRAPH_MAX_FILES` | 20000 | 🛡 | `reverse/android_graph.py:228` (`take()` over the `.java` scan) |
| `NM_AGENTS_REVERSE_ANDROID_GRAPH_MAX_SAMPLE` | 100 | | `reverse/android_graph.py:358` and caller/callee/search samples (`take()`; truncated flags guarded) |
| `NM_AGENTS_REVERSE_EVIDENCE_RAW_CAP` | 20000 | | `reverse/evidence.py:399` (conditional slice: 0 stores the whole raw result) |
| `NM_AGENTS_REVERSE_FIRMWARE_MAX_EXTRACT_FILES` | 20000 | 🛡 | `reverse/firmware.py` (cpio + tar extraction guards now `(max_files and written >= max_files) or …`) |
| `NM_AGENTS_REVERSE_FIRMWARE_MAX_EXTRACT_BYTES` | 1073741824 | 🛡 | `reverse/firmware.py` (same guards, byte side; `1 << 30`) |
| `NM_AGENTS_REVERSE_FIRMWARE_MAX_INVENTORY_LISTED` | 500 | | `reverse/firmware.py:781` (`if not cap or len(listed) < cap`; `listing_capped` guarded) |
| `NM_AGENTS_SKILL_DISTILLATION_MAX_DRAFT_CHARS` | 4000 | | `skill_distillation.py:304` (conditional slice; 0 keeps the whole workflow) |
| `NM_AGENTS_SKILL_EVOLUTION_MAX_DIFF_LINES` | 60 | | `skill_evolution.py:271,281` (rejection guard requires a truthy cap; the prompt says "no line limit" at 0 instead of "at most 0 changed lines") |
| `NM_AGENTS_SKILL_PROVING_MAX_TEST_CHARS` | 8000 | | `skill_proving.py:184` (`code if not cap else code[:cap]`) |
| `NM_AGENTS_WATCHER_DEFAULT_HISTORY_LIMIT` | 100 | | `agents/watcher.py:201,212` (deque `maxlen=None` when `history_limit <= 0`) |
| `NM_AGENTS_WATCHERS_HISTORY_CAP` | 50 | | `agents/watchers.py:1130` (in-memory stale deletion guarded; SQL retention `LIMIT ?` translates 0 → 1_000_000 per slice-23 precedent; `check_history` in-memory branch uses `take()`, SQL branch the same translation) |

### Part B — 12 RESEARCH caps (new area)

| knob | default | enforcement point (0 = …) |
|---|---|---|
| `NM_RESEARCH_DEV_ANSWER_DEFAULT_LIMIT` | 5 | `research/dev_answer.py:615,647` (search limit `max(limit, DEFAULT_LIMIT)`; `<= 0` translates to 1_000_000 because `search/federated.py` raises `SearchError` for `limit <= 0`, and its own unlimited translation is 1_000_000) |
| `NM_RESEARCH_DEV_ANSWER_MAX_CODE_BLOCKS` | 3 | `research/dev_answer.py:726` (collection break guarded; `take()`) |
| `NM_RESEARCH_DEV_ANSWER_MAX_SENTENCES` | 6 | `research/dev_answer.py:546` (`take()`) |
| `NM_RESEARCH_EXTRACTION_DEFAULT_LIMIT` | 10 | `research/extraction.py` (`retrieve_papers` no longer does `max(1, int(limit))`; combined set via `take()`) |
| `NM_RESEARCH_EXTRACTION_MAX_PER_SOURCE` | 25 | `research/extraction.py:65` (`_per_page` helper: the cap when set, else the API's own max; a large limit still fetches the whole payload, so the cap binds the per-page asked for — see the interaction note below) |
| `NM_RESEARCH_PAPER_GRAPH_QUICK_REF_LIMIT` | 50 | `research/paper_graph.py` (`DEPTH_LIMITS` dict built at import; refs via `take()`) |
| `NM_RESEARCH_PAPER_GRAPH_DEEP_REF_LIMIT` | 100 | same |
| `NM_RESEARCH_PAPER_GRAPH_QUICK_CITING_LIMIT` | 25 | `research/paper_graph.py:519` (citing per-page `max(1, min(limit, 50)) if limit > 0 else 50` — 0 asks for the existing API-side ceiling 50) |
| `NM_RESEARCH_PAPER_GRAPH_DEEP_CITING_LIMIT` | 50 | same |
| `NM_RESEARCH_PAPER_GRAPH_QUICK_NODE_LIMIT` | 40 | `research/paper_graph.py` (nodes: explicit conditional, deliberately not `take(rest, nodes - 1)` — `nodes=1` would make `take(rest, 0)` return everything) |
| `NM_RESEARCH_PAPER_GRAPH_DEEP_NODE_LIMIT` | 60 | same |
| `NM_RESEARCH_PAPER_GRAPH_MAX_EDGES` | 80 | `research/paper_graph.py` (`take()`) |

### Part C — 6 MEDIA caps

| knob | default | enforcement point (0 = …) |
|---|---|---|
| `NM_MEDIA_EXPLORE_FEED_DEFAULT_LIMIT` | 10 | `media/explore/feed.py:274` (loop break guarded — `max(1, int(0))` would have stopped after one claim; explicit `limit=0` now returns all findings) |
| `NM_MEDIA_EXPLORE_FEED_MAX_EXEMPLARS` | 5 | `media/explore/feed.py:101,156` (`take()`; found by probing — the scan regex misses infix `*_MAX_*` names) |
| `NM_MEDIA_LYRICS_CACHE_MAX` | 200 | `media/lyrics.py:570` (eviction guarded by `if _CACHE_MAX and …`) |
| `NM_MEDIA_MUSIC_CARD_TITLE_MAX` | 48 | `media/music_card.py:111` (guarded; whole title kept) |
| `NM_MEDIA_PLAY_ALBUM_SEARCH_LIMIT` | 50 | `media/play_album.py:64` (`_api_limit`: the cap when set, else the API's own max; final merged slice via `take()`) |
| `NM_MEDIA_PLAY_ALBUM_TRACK_LOOKUP_LIMIT` | 200 | same `_api_limit` helper (iTunes 200, Deezer 100, MusicBrainz 100, Discogs 100) |

### Part D — 3 SCAM caps (registration only, new area)

`NM_SCAM_MAX_TEXT_CHARS`, `NM_SCAM_MAX_URLS`, `NM_SCAM_MAX_REASONS`
— all default 0 (already unlimited). They were already env-driven
in `nomorals/scam/signals.py::caps()` with `if cap and …` guards,
but invisible to the registry. This slice adds the `SCAM_CAPS`
table and registration loop; behaviour is unchanged. They account
for the +3 unlimited.

### Part E — 1 RESOURCE cap (registration only, new area)

`NM_RESOURCE_HISTORY` (default 120) — already in `_ENV_MAP`,
now registered in `nomorals/os/resources.py`. Enforcement
changed: before, `deque(maxlen=max(2, self.history_size))`, so
env `0` meant maxlen 2; after, `maxlen=None if
self.history_size <= 0 else max(2, self.history_size)`, so `0`
means an unbounded deque.

## Wiring

- `CAP_OWNER_MODULES` in `nomorals/tools/core_surfaces.py`
  gained 28 modules (19 agents, 3 research, 4 media, scam,
  resources — `nomorals.scam.signals` and
  `nomorals.os.resources` among them).
- `_ENV_MAP` in `nomorals/core/config.py` gained **43 new keys**
  (25 agents + 12 research + 6 media); the 3 scam + 1 resource
  keys already existed there.
- Totals + `EXPECTED_AREAS` updated in
  `tests/test_caps_slice13.py`, `tests/test_caps_slice19.py`
  (also the caps-view counts: header `caps: 613`, default view
  `+573 more`, zero-show 613, small-number `+611 more`),
  `tests/test_caps_slice20.py`, `tests/test_caps_slice21.py`,
  `tests/test_caps_slice22.py`, `tests/test_caps_slice23.py`.

## Corrections found while probing

- **`research/dev_answer.py` missed site:** `ranked =
  sorted(...)[:limit]` returned nothing when `limit` was 0
  (the default-limit path). Now `take(sorted(...), limit)`.
- **`_MAX_EXEMPLARS` missed by the scan:** the slice-19 AST
  regex only matches prefix/suffix cap names; infix `*_MAX_*`
  names are invisible to it. The next slice should also sweep
  infix names.
- **`MAX_EXTRACT_BYTES` / `MAX_PER_SOURCE` missed by the
  scan:** a bit-shift RHS (`1 << 30`) is not a plain numeric
  literal, and `MAX_PER_SOURCE` was misflagged as already
  converted. Probing, not just the scan, is what finds these.
- **MusicBrainz limit probe (2026-12-14):** `limit=100`
  returned HTTP 200; `limit=101` and `limit=200` returned HTTP
  503 error/busy. iTunes `limit=1000000` returned HTTP 200
  (clamps). Deezer `limit=1000` returned HTTP 403
  (inconclusive); conservative 100 chosen. The code comment
  records the MusicBrainz 100 ceiling. (Probe used
  `/ws/2/release/`; the code uses `/ws/2/release-group/` —
  both WS2 search endpoints under the same documented cap.)
- **Pumpdesk typed-limit nuance:** `parse_board_filters`
  with `MAX_LIMIT=0` stores a typed limit raw, but a typed
  `0` falls through to the default in `board_rows`/`desk.py`
  (`limit=int(filters.get("limit") or _board.DEFAULT_LIMIT)`),
  so only `DEFAULT_LIMIT=0` makes the board itself unlimited.
  The code comment now says this accurately.
- **Extraction interaction:** if both `DEFAULT_LIMIT=0` and
  `MAX_PER_SOURCE=0`, each source still fetches the 25 fallback
  per page; the combined set is not sliced, but the per-source
  fetch stays bounded by that fallback unless the user raises
  `MAX_PER_SOURCE`. The cap binds the per-page asked for, not
  the number of results taken from a payload that returns more.

## Excluded (probed, with evidence)

Hardcoded constants deliberately **not** converted:

- **Weight / tuning thresholds, not bounds** (0 forces the
  weight to zero or clamps everything to the minimum; it lifts
  nothing): `MAX_WEIGHT` (2.5, `research/consensus.py` —
  `max(MIN_WEIGHT, min(MAX_WEIGHT, weight))`),
  `_TASTE_W_MAX` (3.0, `media/dj_engine.py` — symmetric clamp
  `max(-3.0, min(3.0, w))`), `STROKE_CHAMFER_MAX` (20.0,
  `media/photo_editor/effects.py` — geometry threshold
  comparisons).
- **Format/design bound** (0 would reject every input):
  `MAX_COMPS` (4, `media/textures/tiles.py` — validation `if
  comps < 1 or comps > MAX_COMPS`).
- **Timeouts / durations, not caps** (slice-21 precedent):
  `_FETCH_TIMEOUT` (15.0, `media/play_album.py`),
  `_HTTP_TIMEOUT` (20.0, `media/sources.py` and
  `media/spotify_meta.py`), `_PROVISION_TIMEOUT` (1800,
  `media/edit_engine/render3d_rust.py`), `PICK_TTL` /
  `PICK_TOMBSTONE_TTL` (1800.0, `media/picklist.py` — slice 23
  already identified the picklist TTLs as timeouts).

Already-converted media constants found during probing (scan
false positives — do **not** re-convert): `MAX_SIZE` in
`media/material/eval.py` (already `NM_MATERIAL_MAX_SIZE`),
`MAX_ITEMS` in `media/photo_editor/descriptor.py` (legacy
default for `NM_MEDIA_PHOTO_MAX_ITEMS`), `MAX_SWEEPS_PER_DAY`
in `media/explore/jobs.py` (already
`NM_EXPLORE_MAX_SWEEPS_PER_DAY`), `MAX_ITER` in
`media/cad/solver.py` (legacy default for
`NM_MEDIA_CAD_MAX_ITER`).

## Precise-scan remainder (slice 22) — resolved this slice

- **RESOURCE:** only `NM_RESOURCE_HISTORY` was a cap and was
  converted. The other `NM_RESOURCE_*` keys are thresholds,
  durations, fractions, tick counts or a boolean — excluded
  with evidence and asserted not registered:
  `NM_RESOURCE_CPU_THROTTLE`, `NM_RESOURCE_CPU_CRITICAL`,
  `NM_RESOURCE_MEM_THROTTLE`, `NM_RESOURCE_MEM_CRITICAL`,
  `NM_RESOURCE_DISK_THROTTLE`, `NM_RESOURCE_DISK_CRITICAL`,
  `NM_RESOURCE_BATTERY_MIN`, `NM_RESOURCE_BATTERY_THROTTLE`,
  `NM_RESOURCE_THERMAL_WARM_C`, `NM_RESOURCE_THERMAL_HOT_C`,
  `NM_RESOURCE_MAX_PRESSURE`, `NM_RESOURCE_RESERVE_PCT`,
  `NM_RESOURCE_RESERVE_MIN_MB`, `NM_RESOURCE_CALM_SECONDS`,
  `NM_RESOURCE_UP_TICKS`, `NM_RESOURCE_STEAL_WARN`,
  `NM_RESOURCE_STEAL_CRITICAL`, `NM_RESOURCE_PSI_MEM_WARN`,
  `NM_RESOURCE_PSI_MEM_FULL_CRIT`, `NM_RESOURCE_METERED`.
  (CPU/mem/disk/steal/PSI are pressure fractions or percentages
  that trigger throttle/critical/warn states; battery/thermal
  are thresholds; reserve is a budget reserve fraction/floor;
  `CALM_SECONDS` is a sustained-calm duration; `UP_TICKS` is a
  sustained tick count before the ladder steps up — `0` means
  step up immediately, a tuning threshold; `METERED` is a
  boolean.)
- **SCAM:** the three caps above were registered; the remainder
  is excluded and asserted not registered:
  `NM_SCAM_REVIEW_AT`, `NM_SCAM_SUSPICIOUS_AT`,
  `NM_SCAM_OVERLAP_AT` (matched-weight thresholds),
  `NM_SCAM_THRESHOLD_MODE`, `NM_SCAM_LINK_MODE` (mode strings).
- **RETRIEVAL:** already excluded in slice 22, no new work:
  `NM_RETRIEVAL_MMR_LAMBDA`, `NM_RETRIEVAL_RRF_K`,
  `NM_RETRIEVAL_BM25_K1`, `NM_RETRIEVAL_BM25_B`,
  `NM_RETRIEVAL_HASH_DIM` (ranking params / vector sizing, not
  bounds).

## What is left for later slices

- Re-measured after this slice (same AST scan): **364 total,
  151 enforced, 142 legacy** (was 405 / 211 / 146; the scan is
  heuristic — its area counts shift as constants become
  env-driven, so treat these as a trend, not an audit).
  Enforced remaining by area: social 22, tools 19, maps 7,
  community 5, core 8, media 4, music 4, shows 4, anime 3,
  audio 3, books 3, characters 3, codews 3, health 3, memory 4,
  missions 3, stream 3, sync 3, plus smaller clusters.
  Agents and research are at **0 enforced** by this scan.
- **Social (22) and tools (19) were not converted in this
  slice** despite being priority areas — the tranche filled at
  47 caps (larger than slice 23's 41). Next slice should
  re-measure and prioritise social/tools remainder, then
  remaining media and smaller clusters.
- **Legacy constants: 142** (definition only, no code use) —
  media 55 and games 21 dominate.
- **Inline literals** (`[:N]` etc.) still not exhaustively
  scanned.
- **Infix cap names** (`*_MAX_*`, `*_CAP_*` mid-name) escape
  the slice-19 scan regex; the next slice should sweep them.
- Behavioural coverage gaps, honestly noted: `dissect`
  (`_dex_census` needs real dex bytes) and `skill_evolution`
  (the full loop needs context/brain) are covered by the
  registry/env-constant probe and the guard code, not by a
  full behavioural test. The `board_rows` fake-store seam only
  exercises the `take()` path with `INSUFFICIENT_DATA`
  dossiers, not the scoring gates.

## Tests

New: `tests/test_caps_slice24.py` — **41 tests** (registry
totals, per-spec registration with defaults/area/protective/
owner module for all 47, `_ENV_MAP` coverage for all 47,
owner-module coverage, `cap_value` resolution for all 47,
env→module-constant in a fresh interpreter for the 43
constant-owning specs at probe value and at 0, registration
checks for the scam table and the resource history deque,
0-lifts-the-limit behavioural probes for the arena store,
button picks, command/reply claims, owner replies, runtime
env/expression/fonts/makers, pumpdesk board parse + rows,
android-graph search, evidence raw cap, firmware extraction +
inventory, skill distillation/proving, watcher history,
watchers store, dev-answer sentences/code-blocks/limit,
extraction per-page, paper-graph citing per-page, explore
feed claims/exemplars, lyrics cache, music-card title,
play-album api-limit + search, scam truncation, and the
10-entry hardcoded exclusion list plus the 30-key
threshold/mode exclusion list, both halves asserted).

Updated: totals + `EXPECTED_AREAS` in
`tests/test_caps_slice13.py`, `tests/test_caps_slice19.py`
(also the caps-view counts), `tests/test_caps_slice20.py`,
`tests/test_caps_slice21.py`, `tests/test_caps_slice22.py`,
`tests/test_caps_slice23.py`.

Cap suites (pytest under `~/.venv-s10/bin/python`):
- The 12 cap files (`test_caps_slice24/23/22/21/13/19/20/6`,
  `test_core_caps_round`, `test_media_caps`,
  `test_config_mapping`, `test_media_pipeline_g3`): baseline
  for the prior 11 files was exit 0 on this branch before the
  new tests (slice 23's doc: 306 tests); branch **347 tests
  (306 + 41 new), 347 passed, 0 failed**.

Wide suites (branch, 27 files touching the converted modules):
**973 collected — 932 passed, 10 failed, 31 errors.** All 10
failures and all 31 errors are pre-existing on the pristine
`968867d` base, verified in the `nomorals-2.0-gc-s24-base`
worktree (the 5 files holding the failures/errors re-run
there: the same 10 failures, and the apkforge a2 setup errors
reproduce with the identical SSRF cause): 2
`test_watchers.py` CLI tests (`nm watch add` subprocess
timeout after 120 s — the CLI hangs at boot in this VM), 1
`test_research_paper_graph.py::test_chat_registration`
(`321 != 335` public commands — a count that drifts as
commands are added; this slice adds none), 6 in
`test_maker_tools.py` (makers list-group membership,
removebg BytesIO handling, shorturl/couplepp handlers), 1 in
`test_gapfix_watch_loop.py` (`test_ensure_is_idempotent` —
job-0 already scheduled). The 31 errors are all apkforge
a2/a3/a5 setup errors (`SSRF block: github.com resolves to
private address 198.18.245.176` — the VM's DNS resolves
github.com to a CGNAT address; unrelated to this slice).

## Boot probe

`NM_HOME=<fresh dir> python -m nomorals core caps` → exit 0 in
~36 s, header `caps: 613 · unlimited: 206 · protective: 175`.
`--json` agrees (613/206/175) and the new keys
(`NM_AGENTS_REVERSE_FIRMWARE_MAX_EXTRACT_BYTES`,
`NM_AGENTS_PUMPDESK_BOARD_MAX_LIMIT`,
`NM_RESEARCH_PAPER_GRAPH_MAX_EDGES`,
`NM_MEDIA_EXPLORE_FEED_MAX_EXEMPLARS`,
`NM_SCAM_MAX_TEXT_CHARS`, `NM_RESOURCE_HISTORY`,
`NM_AGENTS_WATCHERS_HISTORY_CAP`,
`NM_RESEARCH_EXTRACTION_MAX_PER_SOURCE`) are all present.
The only stderr is the pre-existing "no llm.provider
configured — SCRIPTED MOCK provider" warning (isolated home,
no provider configured). "Devon: ready" was **not** observed
— only `core caps` was run, not a full boot.
