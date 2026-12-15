# Caps sweep — slice 25 (round 7: social + tools hardcoded constants)

Branch: `feat/games-classes-improve-slice25` (base `9b92b83`, slice 24).
Registry before: **613 caps** (206 unlimited, 175 protective).
Registry after: **658 caps** (206 unlimited, 188 protective) — **+45**.

## Worktree incidents (before starting)

The `nomorals-2.0-gc-s25` worktree arrived mid-checkout again:
the first `git status` showed the familiar thousands of deleted
files, staged. The setup `git worktree add` was still running
(`git reset --hard` in flight, `index.lock` held); after it
finished, `git status` was clean at `9b92b83` with no restore
needed. Verified clean before touching anything.

One self-inflicted incident while editing: a no-op `muse.edit`
on `nomorals/social/chat/group_surface.py` (old_text == new_text
except for a trailing newline) joined two import lines into
`from ...community.federations import FederationStorefrom ...`.
Caught immediately by `py_compile` of all edited files and
fixed by restoring the newline. Lesson: never issue an edit
whose old and new text are identical modulo a newline.

## Census (before building)

Per the census skill: slice 24's AST scan (`/tmp/cap_scan24.py`)
was re-run live on this branch — **364 total, 151 enforced,
142 legacy**, identical to slice 24's re-measurement (social 22,
tools 19, agents and research at 0 enforced). A second scan
written for this slice (`/tmp/cap_scan25.py`, same method plus
an infix `_(MAX|CAP|LIMIT)_` sweep) found the infix population
the prefix/suffix regex misses: 380 infix-named constants, 294
enforced by the Name-use check — most are already-converted
defaults or non-caps, but 10 of this slice's 45 come from it.

Every converted constant was probed at its enforcement point
first. The recurring trap, again: a plain `items[:N]` slice
returns *nothing* when N is 0, and `items[-N:]` returns
*everything* when N is 0 — so 0 = unlimited has to be built at
each site, never assumed from the constant's name. Two new
variants of the trap this slice:

- **Default-arg binding.** `db_query(limit=_ROW_LIMIT_DEFAULT)`,
  `create_procedural(max_attempts=MAX_ATTEMPTS)`,
  `list_traces(limit=DEFAULT_LIST_LIMIT)`,
  `Outbox(max_entries=OUTBOX_MAX_ENTRIES)` and
  `_fetch(cap=_FETCH_CAP)` bind the import-time value, so an
  in-process monkeypatch of the module constant does not move
  them. The tests pass the (patched) module global explicitly
  for those sites; the env→constant subprocess probe covers
  the import-time binding itself.
- **Import-time snapshots.** `button_pagination._PLATFORM_MAX`
  was a dict built once from the two page caps, so patching
  the caps would not have moved it. It is now a `_ceiling()`
  helper that reads the live globals.

## What this slice converted (45)

### Part A — 32 SOCIAL caps

| knob | default | protective | enforcement point (0 = …) |
|---|---|---|---|
| `NM_SOCIAL_BSKY_GRAPHEME_LIMIT` | 300 | 🛡 | `adapters/bluesky.py` (`_fits` guard; fallback slice guarded — 0 = no local split) |
| `NM_SOCIAL_BSKY_BYTE_LIMIT` | 3000 | 🛡 | same `_fits` guard |
| `NM_SOCIAL_BSKY_MAX_THREAD_POSTS` | 10 | | `adapters/bluesky.py:230` (refusal guarded) |
| `NM_SOCIAL_BSKY_MAX_IMAGES` | 4 | 🛡 | `adapters/bluesky.py:300` (attach loop guarded) |
| `NM_SOCIAL_MASTODON_MAX_ATTACHMENTS` | 4 | 🛡 | `adapters/mastodon.py:102` (`take()`) |
| `NM_SOCIAL_BAILEYS_BURST_MAX` | 5 | 🛡 | `chat/baileys_guard.py:155,173` (refusal guarded; `state_dict` via `tail()`) |
| `NM_SOCIAL_BRANDMARK_WIDTH_MAX_PX` | 460 | | `chat/brandmark.py:185` (`min` guarded; 0 keeps the fitted width) |
| `NM_SOCIAL_BRANDMARK_MAX_HEIGHT_FRACTION` | 0.085 | | `chat/brandmark.py:195` (height term only exists when the fraction is set) |
| `NM_SOCIAL_BRANDMARK_MAX_HEIGHT_WIDTH_FRACTION` | 0.03 | | same (width term only refines an existing height term) |
| `NM_SOCIAL_BUTTON_LIST_PAGE_MAX` | 10 | 🛡 | `chat/button_pagination.py` (`clamp_page_size` returns 0 = unbounded; `plan_pages` puts every button on one page at 0) |
| `NM_SOCIAL_BUTTON_NATIVE_PAGE_MAX` | 3 | 🛡 | same |
| `NM_SOCIAL_CHANNELTEXTS_MAX_PULL` | 500 | | `chat/channeltexts.py:150` (clamp skipped at 0) |
| `NM_SOCIAL_CONTROL_MAX_STACK_DEPTH` | 5 | | `chat/control.py` (defined) — enforced in `agents/partner/runtime.py:13096` (guarded there; the import is function-local so it re-reads the live value) |
| `NM_SOCIAL_CONTROL_MENU_SESSION_PAGE_MAX` | 3200 | 🛡 | `chat/control.py:2091` (page split guarded; 0 = one page) |
| `NM_SOCIAL_CREATION_MAX_ATTEMPTS` | 3 | | `chat/creation.py` (attempt loop rebuilt as `while budget is None or n < budget`; 0 = unlimited attempts, still terminated by the no-repair break) |
| `NM_SOCIAL_EXPRESSION_AUTO_COLLECT_ROOM_CAP` | 300 | | `chat/expression.py:1288` (`_cap_gate` guarded) |
| `NM_SOCIAL_GROUP_BACKUP_MAX_KEEP` | 30 | | `chat/group_backup.py:148,722` (clamp skipped at 0; `set_backup_schedule` validation accepts any positive keep at 0) |
| `NM_SOCIAL_GROUP_ROSTER_MAX_PROBE_LEDGER` | 200 | | `chat/group_roster_diff.py:368` (skip guarded) |
| `NM_SOCIAL_GROUP_SURFACE_IDENTITY_HISTORY_CAP` | 50 | | `chat/group_surface.py:1657,1666` (`tail()` + `trim_inplace()` — `del history[:-0]` would delete nothing by accident) |
| `NM_SOCIAL_LIVING_CARDS_PENDING_CAP` | 2048 | | `chat/living_cards.py:392` (overlay eviction guarded) |
| `NM_SOCIAL_MOCK_SCREENS_MAX_DATA_TEXT` | 50 | | `chat/mock_screens/authoring.py:771` (validation guarded; message names the open bound at 0) |
| `NM_SOCIAL_MOCK_SCREENS_MAX_BULK_DATA` | 999 | | `chat/mock_screens/demo_data.py:284` (`_check_count` guarded) |
| `NM_SOCIAL_MOCK_SCREENS_MAX_BULK_SCREEN_ROWS` | 200 | | same `_check_count` |
| `NM_SOCIAL_PROGRESS_MAX_TRACE_STEPS` | 12 | | `chat/progress.py:330` (elision guarded; 0 shows every step) |
| `NM_SOCIAL_STICKER_PACKS_MAX_PACK_ITEMS` | 200 | 🛡 | `chat/sticker_packs.py:163,244` (pack-full refusals guarded) |
| `NM_SOCIAL_WEBSHOT_FETCH_CAP` | 12000000 | 🛡 | `chat/webshot.py:764,775` (`resp.read()` whole body at 0 — `resp.read(0)` would return nothing) |
| `NM_SOCIAL_CONTENT_BUTTONS_MAX_ACTIONS` | 6 | | `chat/content_buttons.py:226` (`_add` guard) |
| `NM_SOCIAL_CONTENT_BUTTONS_MAX_MENTIONED` | 4 | | `chat/content_buttons.py:127` (`take()`) |
| `NM_SOCIAL_CONTENT_BUTTONS_MAX_VERBS` | 3 | | `chat/content_buttons.py:178` (`take()`) |
| `NM_SOCIAL_CONTENT_BUTTONS_MAX_RELATED` | 2 | | `chat/content_buttons.py:194` (`take()`) |
| `NM_SOCIAL_GROUP_SCAMLINK_CACHE_MAX_ENTRIES` | 200 | | `chat/group_scamlink.py:329,336` (both eviction passes guarded — at 0 the oldest-eviction `min()` on an empty cache would raise) |
| `NM_SOCIAL_WHATSAPP_OUTBOX_MAX_ENTRIES` | 200 | | `chat/whatsapp.py:252,296` (`max(1, …)` replaced — it would have shrunk a 0 queue to one entry; oldest-drop guarded) |

### Part B — 13 TOOLS caps

| knob | default | protective | enforcement point (0 = …) |
|---|---|---|---|
| `NM_TOOLS_A2A_CHAT_TEXT_CAP` | 4000 | | `tools/a2a_client.py:1893,1911` (both truncation sites guarded) |
| `NM_TOOLS_CONTEXT_PACK_TEST_FILES_MAX` | 3 | | `tools/context_pack.py:751` (trim loop guarded) |
| `NM_TOOLS_DATABASE_MAX_LIMIT` | 5000 | 🛡 | `tools/database.py:149` (clamp skipped at 0) |
| `NM_TOOLS_DATABASE_ROW_LIMIT_DEFAULT` | 25 | | `tools/database.py:149` (infix name; 0 = no forced LIMIT — `_force_limit(sql, 0)` would append `limit 0` and return nothing, so the SQL rides as typed) |
| `NM_TOOLS_GIT_DIFF_CAP` | 50000 | | `tools/git.py:115` (truncation guarded) |
| `NM_TOOLS_IMPORT_GRAPH_CACHE_LIMIT` | 8 | | `tools/import_graph.py:303` (oldest eviction guarded) |
| `NM_TOOLS_IMPORT_GRAPH_MAX_PARSE_BYTES` | 2000000 | 🛡 | `tools/import_graph.py:290` (oversize skip guarded) |
| `NM_TOOLS_LANDABILITY_SILENT_FAILURE_CAP` | 30 | | `tools/landability.py:171` (deduction-points ceiling lifted at 0 — every shape deducts) |
| `NM_TOOLS_REPO_INDEX_MAX_TREE_DEPTH` | 6 | | `tools/repo_index.py:786` (deep-tail collapse guarded) |
| `NM_TOOLS_REPO_INDEX_MAX_TREE_WIDTH` | 80 | | `tools/repo_index.py:803` (`take()`; "+N more" node guarded) |
| `NM_TOOLS_SANDBOX_MAX_OUTPUT` | 20000 | | `tools/sandbox_code.py:216,245,246` (capture given a 1 GiB ceiling at 0 because `run_sandboxed` truncates at its `max_output` and 0 there would capture nothing; return values untruncated at 0) |
| `NM_TOOLS_SECRET_SCAN_MAX_FILE_BYTES` | 2000000 | 🛡 | `tools/secret_scan.py:149` (oversize skip guarded) |
| `NM_TOOLS_TRACE_VIEW_DEFAULT_LIST_LIMIT` | 10 | | `tools/trace_view.py:357` (`if limit and …` — the old `max(1, limit)` would have forced 1 row at 0) |

## Wiring

- `CAP_OWNER_MODULES` in `nomorals/tools/core_surfaces.py`
  gained 31 modules (21 social, 10 tools).
- `_ENV_MAP` in `nomorals/core/config.py` gained **45 new keys**
  (32 social + 13 tools).
- Totals + `EXPECTED_AREAS` updated in
  `tests/test_caps_slice13.py`, `tests/test_caps_slice19.py`
  (also the caps-view counts: header `caps: 658`, default view
  `+618 more`, zero-show 658, small-number `+656 more`),
  `tests/test_caps_slice20.py`, `tests/test_caps_slice21.py`,
  `tests/test_caps_slice22.py`, `tests/test_caps_slice23.py`,
  `tests/test_caps_slice24.py`.

## Corrections found while probing

- **`button_pagination._PLATFORM_MAX` snapshot:** the dict was
  built once at import from the two page caps, so patching the
  caps would not have moved it. Replaced by a `_ceiling()`
  helper that reads the live globals; `platform_max` and
  `clamp_page_size` both go through it.
- **`group_scamlink._cache_put` empty-cache trap:** at cap 0
  the second `len(cache) >= 0` eviction pass would have run
  `min()` on an empty cache and raised `ValueError`. Both
  passes are now guarded by the cap's truthiness.
- **`whatsapp.Outbox` `max(1, …)` trap:** the constructor
  clamped `max_entries` to at least 1, so a 0 cap would have
  silently shrunk the queue to one entry instead of
  unbounding it.
- **`mock_screens` import depth:** the two mock_screens files
  sit one level deeper than the other social/chat modules, so
  `from ...core.limits` resolved to the nonexistent
  `nomorals.social.core` and both modules failed to import
  (caught by `caps_data()`: `unavailable` listed both).
  Fixed to `from ....core.limits`.
- **`trace_view.list_traces` `max(1, limit)`:** the old break
  condition forced at least one row, so a 0 limit would have
  listed exactly one conversation instead of all of them.

## Excluded (probed, with evidence)

Hardcoded constants deliberately **not** converted:

- **Timeouts / durations, not caps** (slice-21 precedent — 0
  would mean "no timeout" (hang forever), and for the two
  sandbox ceilings "run for 0 seconds", refusing everything):
  `_STT_TIMEOUT` (300.0, `tools/audio.py`),
  `_TTS_TIMEOUT` (120.0, `tools/audio.py`),
  `_DEFAULT_TIMEOUT` (60, `tools/git.py`),
  `MAX_TIMEOUT` (300.0, `tools/sandbox_code.py`),
  `MAX_TIMEOUT_POWER` (1800.0, `tools/sandbox_code.py`),
  `_PROBE_TIMEOUT` (5.0, `tools/shell.py`),
  `SEARCH_TIMEOUT` (8.0, `tools/web.py`).
- **Quarantine backoff duration, not a count bound:**
  `_QUARANTINE_CAP` (1800.0, `tools/proxy_rotation.py`) —
  `min(_QUARANTINE_CAP, base * 2**n)` seconds added to
  `time.monotonic()` for `quarantined_until`.
- **Definition-only legacy, no enforcement site anywhere in
  the repo** (repo-wide grep finds only the definition line):
  `FULL_LIST_CAP` (20000, `social/chat/group_roster_diff.py` —
  a promised-but-unused adapter ceiling),
  `MAX_PULL` (500, `social/chat/convtexts.py` — a comment-only
  echo of channeltexts' bound; nothing reads it).

## Precise-scan remainder (re-measured after this slice)

Same AST scan (`/tmp/cap_scan24.py`): **330 total, 106 enforced,
138 legacy** (was 364 / 151 / 142; enforced −45, exactly this
slice's 45 conversions). Enforced remaining by area: maps 7,
community 5, core 7, media 4, music 4, shows 4, games 4,
memory 4, llm 4, anime 3, audio 3, books 3, characters 3,
health 3, missions 3, stream 3, sync 3, autonomy 2, codews 2,
goals 2, hardware 2, impossible 2, integrations 2, mesh 2,
partner 2, storage 2, triage 2, voice 3, plus singletons
(cmdline, cognition, computer, connectors, console, documents,
learn, marketing, media_edit, museum.py, relay, scheduler,
skills, vision, wisdom, workspace). **Social and tools are at
0 enforced** by this scan. (The scan is heuristic — its area
counts shift as constants become env-driven, and its
converted-detection is name-only, so a converted name shared
with another module can misflag that module's constant; treat
these as a trend, not an audit.)

## What is left for later slices

- Remaining enforced clusters from the post-slice scan (106):
  maps 7, community 5, core 7, media 4, music 4, shows 4,
  games 4, memory 4, llm 4, plus the 3s and smaller clusters
  above. Social and tools are done by this scan.
- **Legacy constants: 138** (definition only, no code use) —
  media 55 and games 21 dominate.
- **Inline literals** (`[:N]` etc.) still not exhaustively
  scanned.
- **Infix cap names** still to sweep beyond social/tools:
  media has ~36 infix candidates (`_MAX_FAILURES = 0` failure
  stores, `_MAX_BPM`, `_MAX_CRITIQUES`, `PLATFORM_CAP_BYTES`,
  `TELEGRAM_VIDEO_CAP_BYTES`, `DEFAULT_MAX_CHARS`,
  `DEFAULT_MAX_CONCURRENT`, `DEFAULT_MAX_DIMENSION`,
  `DEFAULT_MAX_SIZE`, …), tools has more (`_MAX_BODY`,
  `_MAX_POLLS`, `_MAX_PARSE_BYTES` in `code_graph.py`,
  `_DISCOVERY_MAX_CANDIDATES`, `DEFAULT_MAX_AGENTS`,
  `DEFAULT_MAX_PAYLOAD_BYTES`, `DEFAULT_MAX_SPANS`,
  `HISTORY_MAX_DAYS/ROWS`, `DESKTOP/PHONE_MAX_BYTES/SECONDS`,
  `DEFAULT_MAX_DIMENSION/IMAGE_BYTES`, …), plus
  `RATE_LIMIT_PER_HOUR` (postiz), `SAVED_MAX_BYTES` /
  `MEDIA_CACHE_MAX_BYTES` / `ORIGINALS_MAX_BYTES` (personal),
  `OUTBOX`-style queues elsewhere. Note `_MAX_FAILURES = 0`
  entries are already-unlimited failure-store caps — check
  whether they are registered before converting.
- Behavioural coverage gaps, honestly noted: bluesky
  images/thread refusal, mastodon upload, brandmark burn,
  expression cap gate, roster probe, group-surface identity
  history, a2a chat text and context-pack trim are covered by
  the registry/env-constant probe and the guard code, not by
  a full behavioural test.

## Tests

New: `tests/test_caps_slice25.py` — **32 tests** (registry
totals, per-spec registration with defaults/area/protective/
owner module for all 45, `_ENV_MAP` coverage for all 45,
owner-module coverage, `cap_value` resolution for all 45,
env→module-constant in a fresh interpreter for all 45 at
probe value and at 0, 0-lifts-the-limit behavioural probes for
bluesky split, baileys pacer + state tail, button pagination,
channeltexts pull, control menu pages, creation attempt
budget, group-backup keep, living-cards overlay, mock-screens
counts, progress trace elision, sticker-pack refusal,
webshot fetch, content-button bounds, scam-link cache,
WhatsApp outbox, database limits, git diff, import-graph
cache + parse bytes, landability deductions, repo-index tree,
sandbox output, secret-scan file bytes, trace-view list, and
the 10-entry hardcoded exclusion list, both halves asserted).

Updated: totals + `EXPECTED_AREAS` in
`tests/test_caps_slice13.py`, `tests/test_caps_slice19.py`
(also the caps-view counts), `tests/test_caps_slice20.py`,
`tests/test_caps_slice21.py`, `tests/test_caps_slice22.py`,
`tests/test_caps_slice23.py`, `tests/test_caps_slice24.py`.

Cap suites (pytest under `~/.venv-s10/bin/python`, 13 files:
the 12 above + `tests/test_caps_slice25.py`):
- Clean baseline, pristine base worktree at 9b92b83 (12 files):
  **347 passed, 0 failed.** (An earlier baseline attempt was
  contaminated — started in the slice-25 worktree while edits
  were landing — and is discarded; the clean rerun is the
  baseline. A runtime restart also interrupted one rerun
  mid-flight; the completed rerun is the one counted here.)
- Branch: **379 passed, 0 failed** (347 + 32 new slice-25
  tests). Slice 19's guard test stays green.

Wide suites (36 files touching the converted modules, run under
`~/.venv-s10/bin/python`, 1,135 tests collected):
- Branch: **1,095 passed, 40 failed.**
- Clean base (same 36 files, pristine 9b92b83): **1,095 passed,
  40 failed — the identical 40 failures.** Slice 25 introduces
  zero regressions in this set. The 40 are pre-existing (e.g.
  menu font-styling mismatch in `test_bot_menu_session.py`,
  a lambda-arity bug in the `test_command_stack.py` fixtures,
  `actor 'system' lacks 'db.read'` in `test_trace_view.py`,
  WhatsApp media/follow-up form mismatches, a2a unreachable
  handling, tools-sweep registry rendering).
- Two earlier base wide attempts were invalid and are
  discarded, not counted: the first died mid-summary
  (exit 120) and the rerun showed 419 failures — both were
  `/tmp` (512 MB tmpfs) filling to 100% with stale
  `pytest-of-root` temp dirs (`OSError: [Errno 28] No space
  left on device`, 483 mentions). After freeing 407 MB of
  stale pytest temp dirs, the clean base rerun completed with
  0 disk errors and the identical failure set to the branch.
  The branch wide run itself shows 0 disk errors.

## Boot probe

Isolated `NM_HOME=/tmp/nm_home_s25`, `python -m nomorals core
caps`: exit 0 in ~11 s, header `caps: 658 · unlimited: 206 ·
protective: 188`; `--json` confirms the same counts and that
the new keys are present (e.g. `NM_SOCIAL_BSKY_BYTE_LIMIT`,
`NM_SOCIAL_BUTTON_NATIVE_PAGE_MAX`,
`NM_SOCIAL_CONTROL_MAX_STACK_DEPTH`,
`NM_SOCIAL_WHATSAPP_OUTBOX_MAX_ENTRIES`,
`NM_TOOLS_DATABASE_ROW_LIMIT_DEFAULT`,
`NM_TOOLS_IMPORT_GRAPH_MAX_PARSE_BYTES`,
`NM_TOOLS_SANDBOX_MAX_OUTPUT`,
`NM_SOCIAL_BRANDMARK_MAX_HEIGHT_FRACTION`). Only stderr is
the pre-existing mock-provider warning (no provider
configured in the isolated home). No full boot was run, so
"Devon: ready" is **not** claimed.
