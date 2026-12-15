# Caps sweep, slice 28 — legacy constants (round 6) + inline / class-attribute / BinOp caps + tools/social remainder

Branch: `feat/games-classes-improve-slice28` (base `52a07ba`, slices 1–27).
Worktree: `~/workspace/nomorals-2.0-gc-s28`.

## Worktree incident

The slice-28 worktree initially appeared to contain 7,735 deleted
files: the coordinator's `git worktree add` was still running its
`reset --hard` and the index was mid-write. The fix was to wait for
that process to finish instead of fighting `index.lock`; the
worktree then verified clean at `52a07ba` before any edit (0
modified files). No `git stash` was used anywhere in this slice
(concurrent-agent stash interleaving has lost work before);
baselines use a clean checkout worktree at `52a07ba`. `/tmp` is a
512 MB tmpfs (415 MB free at slice start); all large logs live in
`~/workspace/cap-sweep-scratch/s28/`, not `/tmp`.

## Census

Live re-measurement before edits (isolated `NM_HOME`, `python3 -m
nomorals core caps --json`):

| Measure | Before | After |
| --- | --- | --- |
| Registry caps | 799 | **844** |
| Unlimited (default 0) | 213 | **218** |
| Protective | 230 | **249** |
| Union scan total / enforced / legacy | 533 / 298 / 235 | **502 / 274 / 228** |
| Slice-19-shape scan total / enforced / legacy | 286 / 138 / 148 | **276 / 132 / 144** |

Area changes: agents 118 → 130, tools 32 → 42, social 43 → 59,
media 145 → 147, games 23 → 26, arena 1 → 2, characters 0 → 1.
No registry key was removed.

The legacy count barely moves (148 → 144 in the slice-19 shape,
235 → 228 in the union scan) because most legacy constants were
proved not to be caps at all — see the classification below.
The scan numbers are trend only; the registry diff (exactly 45
new keys, 0 removed) is the authoritative count. The union scan
also misses constants the slice converted anyway
(`CHECKPOINT_KEEP` matches no cap-name pattern; class attributes
like `AlertPolicy.RELEASE_RECORDS_MAX` are module-level
invisible; BinOp values are only partly matched), so the scan
cannot be the census of record.

### Legacy classification

The 148 slice-19 legacy constants were classified with a fast
AST classifier (`~/workspace/cap-sweep-scratch/s28/
legacy_classify3.py`, output `legacy_classified.txt`):

| Class | Slice-19 legacy | Union-only legacy |
| --- | --- | --- |
| IMPORTED — another file really imports or attribute-uses the constant | 39 | 5 |
| SAME-NAME-ONLY — another file mentions the same name but defines its own same-named constant | 29 | 47 |
| TRULY-UNUSED — no mention anywhere else in `nomorals/` | 80 | 35 |

Most "legacy" constants are not live caps: dead constants only
re-exported through `__init__.py`; stale legacy defaults whose
live enforcement already goes through a `caps.py` table or
another env knob (e.g. `media/mocap/wire.py:
MAX_SEND_POINTS_PER_PACKET` → `NM_MEDIA_WIRE_MAX_SEND_POINTS_
PER_PACKET`; `media/show/show.py: MAX_EVENTS` / `MAX_POSED`;
`tools/media_edit.py: MAX_IMAGE_BYTES` / `MAX_VIDEO_BYTES`;
`tools/media_pipeline.py: DEFAULT_MAX_MB` → `NM_MEDIA_MAX_MB`;
`games/engine.py: IDLE_ROOM_TTL` → `NM_GAMES_IDLE_ROOM_TTL_S`,
0 already means never reaped); same-named constants defined
independently in many modules (especially `_MAX_FAILURES`, which
is already covered by registered `NM_CORE_FAILURES_MAX_ENTRIES`
per slice 27); and game-tuning constants rather than caps.
Registering knobs that control nothing would be dishonest, so
they are excluded, not converted — see Exclusions. Whether to
delete the 80 + 35 truly-unused dead constants is a separate
cleanup decision for a later slice; this slice deletes none.

## Conversions (45 new registry keys)

### Agents (12)

| Constant | Key | Default | Protective |
| --- | --- | --- | --- |
| `agents.alert_policy.AlertPolicy.RELEASE_RECORDS_MAX` | `NM_AGENTS_ALERT_POLICY_RELEASE_RECORDS_MAX` | 10 | yes |
| `agents.checkpoints.CHECKPOINT_KEEP` | `NM_AGENTS_CHECKPOINTS_KEEP` | 10 | no |
| `agents.checkpoints.MAX_UNTRACKED_BYTES` | `NM_AGENTS_CHECKPOINTS_MAX_UNTRACKED_BYTES` | 5,242,880 | yes |
| `agents.osint_graph._MAX_EVENTS` | `NM_AGENTS_OSINT_GRAPH_MAX_EVENTS` | 2000 | no |
| `agents.osint_graph._MAX_ENTITIES` | `NM_AGENTS_OSINT_GRAPH_MAX_ENTITIES` | 2000 | no |
| `agents.osint_telegramdb.NEED_BYTES` | `NM_AGENTS_OSINT_TELEGRAMDB_NEED_BYTES` | 3,221,225,472 | yes |
| `agents.pumpdesk.firehose.DEX_DISCOVERY_MAX_NEW` | `NM_AGENTS_PUMPDESK_DEX_DISCOVERY_MAX_NEW` | 10 | no |
| `agents.reverse.android_graph.MAX_FILE_BYTES` | `NM_AGENTS_REVERSE_ANDROID_GRAPH_MAX_FILE_BYTES` | 2,097,152 | yes |
| `agents.reverse.engine._MAX_INSPECT_BYTES` | `NM_AGENTS_REVERSE_ENGINE_MAX_INSPECT_BYTES` | 268,435,456 | yes |
| `agents.reverse.firmware.MAX_TEXT_SCAN_BYTES` | `NM_AGENTS_REVERSE_FIRMWARE_MAX_TEXT_SCAN_BYTES` | 262,144 | yes |
| `agents.reverse.firmware.MAX_GZIP_PEEK` | `NM_AGENTS_REVERSE_FIRMWARE_MAX_GZIP_PEEK` | 4,194,304 | yes |
| `agents.reverse.frida_driver._MAX_INTERCEPT` | `NM_AGENTS_REVERSE_FRIDA_MAX_INTERCEPT` | 200 | no |

Notes:

- `AlertPolicy.RELEASE_RECORDS_MAX` is a class attribute, not a
  module constant; enforcement changed from
  `releases[-AlertPolicy.RELEASE_RECORDS_MAX:]` to
  `tail(releases, AlertPolicy.RELEASE_RECORDS_MAX)`. The
  subprocess env probe resolves dotted attribute paths for it.
- `CHECKPOINT_KEEP` was missed by every scan (no cap-name
  pattern). `prune()` was restructured to `while keep and
  len(ids) > keep:` — the old `while len(ids) > keep` at `keep=0`
  deleted the whole store.
- `NEED_BYTES` needs no 0 guard: the enforcement is `if free <
  int(need_bytes):`, so 0 already means no free-space gate.
- `frida_driver._MAX_INTERCEPT` was dead Python — the live bound
  was the literal `var MAX_INTERCEPT = 200;` inside `_DEFAULT_JS`.
  The template now carries `__MAX_INTERCEPT__` and `_default_js()`
  resolves the live value via `cap_value` at call time; at 0 it
  substitutes `Number.MAX_SAFE_INTEGER`, because a literal JS 0
  would hook nothing (`hooked.length >= MAX_INTERCEPT`).
- `osint_graph._MAX_ENTITIES` is a ceiling on the caller's
  `max_entities` at the `osint_campaign` tool entry (was
  `max(1, min(int(max_entities or 300), 2000))`); at 0 the
  caller's value stands. The `CampaignRunner` itself still does
  `max(1, int(max_entities))` for its own parameter — the cap is
  the entry-point clamp, not the runner's floor.
- `firmware.MAX_GZIP_PEEK` branches at 0 to
  `obj.decompress(data[offset:])` with no `max_length`:
  decompressing with `max_length=0` would return `b""`.

### Arena (1) + characters (1)

| Constant | Key | Default | Protective |
| --- | --- | --- | --- |
| `agents.arena_researcher.rank.DEFAULT_MAX_PROPOSALS` | `NM_ARENA_RESEARCHER_MAX` | 5 | no |
| `characters.learn` (registration-only) | `NM_CHARACTERS_MAX_JOURNAL_ENTRIES` | 0 | no |

Slice 22 deliberately left `DEFAULT_MAX_PROPOSALS` unregistered
because 0 fell back to the default and the resolver hard-clamped
at 20. Both are fixed: `arena_max_proposals()` resolves at call
time via `cap_value`, the `min(20, value)` clamp is gone, 0 now
means unlimited, the filing loop uses `take(ranked,
self.max_proposals)`, and the action's `max_proposals` parameter
changed from `int = 0` to `int | None = None` so an explicit 0
survives the tick path (`max_proposals or None` would have
swallowed it). Minor edge, judged negligible: the resolver's
fallback default is the import-time `DEFAULT_MAX_PROPOSALS`
value, so if the env was set at import and later unset, the
fallback is that import-time value rather than literal 5.

`NM_CHARACTERS_MAX_JOURNAL_ENTRIES` was already env-driven
(`max_journal_entries()` reads it, 0 = unlimited) but
unregistered and absent from `_ENV_MAP`; slice 28 registers it
registration-only. `MAX_ENTRIES = 500` stays as the documented
legacy compatibility default.

### Games (3)

| Constant | Key | Default | Protective |
| --- | --- | --- | --- |
| `games.games.case_bank.constants._SEEN_CAP` | `NM_GAMES_CASE_BANK_SEEN_CAP` | 400 | no |
| `games.laser.constants.MAX_NUM_BULLETS` | `NM_GAMES_LASER_MAX_BULLETS` | 30 | no |
| `games.laser.constants.MAX_NUM_ENEMIES` | `NM_GAMES_LASER_MAX_ENEMIES` | 3 | no |

Case-bank seen trim goes through `trim_inplace(seen, _SEEN_CAP)`.
Laser fire/spawn guards are 0-guarded (`if MAX_NUM_BULLETS and
len(self.bullets) >= MAX_NUM_BULLETS`). Only genuine count caps
were converted — see Exclusions for the laser tuning constants.

### Media (2)

| Constant | Key | Default | Protective |
| --- | --- | --- | --- |
| `media.picklist.PICK_LIMIT` | `NM_MEDIA_PICKLIST_LIMIT` | 8 | no |
| `tools.media_pipeline.DEFAULT_IMAGE_MAX_WIDTH` | `NM_MEDIA_IMAGE_MAX_WIDTH` | 1600 | no |

`PICK_LIMIT` is the picklist cap; the resolver-wide
`limit or 8` semantics in `media/resolver.py` are contained at
the runtime-media call site, which passes
`limit=PICK_LIMIT or 10 ** 18` (slice 27's sentinel precedent),
and the bare-number guard and pick-items slice are 0-safe
(`take(pick_items, PICK_LIMIT)`). `DEFAULT_IMAGE_MAX_WIDTH`
already existed in `_ENV_MAP` but was unregistered;
`compress_image_for_send()` now checks `if max_width and width >
max_width`, so 0 never downscales (Pillow resize to width 0
raises).

### Tools (10)

| Constant | Key | Default | Protective |
| --- | --- | --- | --- |
| `tools.context_pack._NEIGHBOR_DEF_MAX_CHARS` | `NM_TOOLS_CONTEXT_PACK_NEIGHBOR_DEF_MAX_CHARS` | 1400 | no |
| `tools.context_pack._SIG_LINE_MAX_CHARS` | `NM_TOOLS_CONTEXT_PACK_SIG_LINE_MAX_CHARS` | 200 | no |
| `tools.context_pack._ASSERT_MAX_CHARS` | `NM_TOOLS_CONTEXT_PACK_ASSERT_MAX_CHARS` | 200 | no |
| `tools.filesystem.MAX_READ_BYTES` | `NM_TOOLS_FILESYSTEM_MAX_READ_BYTES` | 0 | yes |
| `tools.filesystem.MAX_WRITE_BYTES` | `NM_TOOLS_FILESYSTEM_MAX_WRITE_BYTES` | 0 | yes |
| `tools.filesystem.MAX_RANGE_LINES` | `NM_FS_MAX_RANGE_LINES` | 0 | no |
| `tools.filesystem.MAX_SEARCH_MATCHES` | `NM_FS_MAX_SEARCH_MATCHES` | 0 | no |
| `tools.giftcard._MAX_SCANLINE` | `NM_TOOLS_GIFTCARD_MAX_SCANLINE` | 1_000_000 | yes |
| `tools.music._MAX_SEND_BACKS` | `NM_TOOLS_MUSIC_MAX_SEND_BACKS` | 2 | no |
| `tools.voice_live._MAX_HISTORY_TURNS` | `NM_TOOLS_VOICE_LIVE_MAX_HISTORY_TURNS` | 20 | no |

Filesystem read/write were already 0-guarded at enforcement
(`if cap and ...`); `MAX_RANGE_LINES` / `MAX_SEARCH_MATCHES`
were already env-driven via inline `os.environ.get`, 0 =
unlimited, but unregistered and absent from `_ENV_MAP` — both
registered registration-only in the same file.
`DEFAULT_SEARCH_MATCHES = 100` and `DEFAULT_RANGE_BYTES = 64 *
1024` were left alone: parameter defaults, not hard caps.
Voice-live history trims go through `tail(history,
_MAX_HISTORY_TURNS * 2)` — the old `[-0:]` accidentally
returned everything; `tail()` makes the 0 contract explicit.
Music send-backs: 0 means rework until ears/A&R pass or no
untried fix remains.

### Social (16)

| Constant | Key | Default | Protective |
| --- | --- | --- | --- |
| `social.chat.channeltexts.DEFAULT_LIMIT` | `NM_SOCIAL_CHANNELTEXTS_DEFAULT_LIMIT` | 1000 | no |
| `social.chat.control.PREV_PLACEHOLDER_MAX_CHARS` | `NM_SOCIAL_CHAT_CONTROL_PREV_PLACEHOLDER_MAX_CHARS` | 2000 | no |
| `social.chat.expression.WEAVE_MAX_CUSTOM_EMOJI` | `NM_SOCIAL_CHAT_EXPRESSION_WEAVE_MAX_CUSTOM_EMOJI` | 25 | no |
| `social.chat.live_edit.MAX_CONSECUTIVE_FAILURES` | `NM_SOCIAL_CHAT_LIVE_EDIT_MAX_CONSECUTIVE_FAILURES` | 3 | yes |
| `social.chat.media_convert._MAX_ANIM_FRAMES` | `NM_SOCIAL_CHAT_MEDIA_CONVERT_MAX_ANIM_FRAMES` | 900 | yes |
| `social.chat.media_convert._MAX_ANIM_TOTAL_MS` | `NM_SOCIAL_CHAT_MEDIA_CONVERT_MAX_ANIM_TOTAL_MS` | 60_000 | yes |
| `social.chat.progress_throttle.DEFAULT_MAX_CHUNKS` | `NM_SOCIAL_CHAT_PROGRESS_THROTTLE_MAX_CHUNKS` | 10 | no |
| `social.chat.web._MAX_BODY_BYTES` | `NM_SOCIAL_CHAT_WEB_MAX_BODY_BYTES` | 1_000_000 | yes |
| `social.chat.webnav.REC_MAX_S` | `NM_SOCIAL_CHAT_WEBNAV_REC_MAX_S` | 60.0 | yes |
| `social.chat.webnav.REC_MAX_LONG_S` | `NM_SOCIAL_CHAT_WEBNAV_REC_MAX_LONG_S` | 300.0 | yes |
| `social.chat.webshot.REC_MAX_S` | `NM_SOCIAL_CHAT_WEBSHOT_REC_MAX_S` | 60.0 | yes |
| `social.chat.webshot.REC_MAX_LONG_S` | `NM_SOCIAL_CHAT_WEBSHOT_REC_MAX_LONG_S` | 300.0 | yes |
| `social.chat.whatsapp_communities.DEFAULT_MAX_GROUPS_PER_POST` | `NM_SOCIAL_CHAT_WHATSAPP_MAX_GROUPS_PER_POST` | 20 | no |
| `social.engagement.DEFAULT_LIMIT` | `NM_SOCIAL_ENGAGEMENT_DEFAULT_LIMIT` | 200 | no |
| `social.metrics.DEFAULT_LIMIT` | `NM_SOCIAL_METRICS_DEFAULT_LIMIT` | 200 | no |
| `social.wa_provisioner._DEFAULT_MAX_ATTEMPTS` | `NM_SOCIAL_WA_PROVISIONER_MAX_ATTEMPTS` | 5 | yes |

Notes:

- `channeltexts --limit` parsing changed from `max(1, int(nxt))`
  to `max(0, int(nxt))`, so explicit `--limit 0` means
  unlimited; the span/limit enforcement was already 0-safe.
- `expression.weave_custom_emoji_entities`: explicit `cap=0`
  previously meant weave none; now means weave all, per the
  registry contract. The comment calls the 25 a conservative
  local stand-in for Telegram's appConfig
  `message_animated_emoji_max` — it is the code's own choice,
  not an API-enforced rejection, so it converts; Telegram may
  still cap rendering.
- `webnav` / `webshot` recording ceilings convert despite being
  durations: they are policy ceilings on requested recording
  length, not operation timeouts, and the user's requested
  duration still bounds the work. Both clamp formulas are
  0-aware (`max_seconds=0` used to collapse to `REC_MIN_S`).
  `webnav._SCROLL_MAX_PX_S` stays excluded as a rate.
- `engagement` / `metrics` SQL: at limit 0 the `LIMIT ?`
  clause (and its parameter) is omitted, not set to 0 — SQL
  has no unlimited `LIMIT 0`.
- `wa_provisioner` attempts is a pairing-code brute-force
  guard; 0 is an explicit unlimited opt-in.

## 0-semantics traps found and fixed

- **`checkpoints.prune(keep=0)` deleted the whole store.** The
  old `while len(ids) > keep` loop ran to empty at 0. Now
  `while keep and len(ids) > keep:` — 0 keeps everything.
- **Frida JS 0 hooks nothing.** `hooked.length >= 0` is always
  true, so the template substitutes `Number.MAX_SAFE_INTEGER`
  at 0 instead of a literal 0.
- **Gzip peek `max_length=0` returns `b""`.** The peek branches
  at 0 to an unbounded `decompress(data[offset:])`.
- **Pillow resize to width 0 raises.** The image downscale is
  skipped entirely at 0.
- **Voice-live `history[-0:]` returned everything.** The old
  slice accidentally meant "all" at 0; `tail()` makes the 0
  contract explicit instead of relying on the accident.
- **Progress-throttle `max_chunks=0` sent everything to a
  document.** `route()` is restructured so 0 means unlimited
  chunking / never a document.
- **Web body `length > 0` at cap 0 refused every non-empty
  body.** Only the oversized half is guarded now; the empty-body
  refusal still applies.
- **Webnav `max_seconds=0` collapsed to `REC_MIN_S`.** The clamp
  formula now skips the ceiling at 0 (the 5 s floor still
  applies).
- **Webshot ceiling 0 clamped seconds to 0 before webnav.**
  The max-clamp only applies when the ceiling is truthy.
- **Channeltexts `--limit 0` was clamped to 1.** The parse now
  uses `max(0, ...)`; explicit 0 is unlimited.
- **Expression `cap=0` wove nothing.** Now weaves all.
- **Media-convert anim bounds refused everything at 0.** Both
  refusals are 0-guarded; error messages embed the cap values,
  so the branches are skipped at 0.
- **Engagement/metrics `LIMIT 0` would return no rows.** The
  clause and parameter are omitted at 0.
- **`take()` / `tail()` / `trim_inplace()`**: every first-N
  slice, last-N retention, and list trim goes through the
  `core.limits` helpers (alert-policy releases, osint-graph
  events, case-bank seen list, picklist items, arena filing,
  voice-live history).
- **Default-arg bindings are import-time** (prior-slice
  convention): the media-pipeline `run_pipeline` default arg
  still reads `_env_int("NM_MEDIA_IMAGE_MAX_WIDTH",
  DEFAULT_IMAGE_MAX_WIDTH)`; double resolution is harmless and
  import-time consistent.
- **`or DEFAULT` traps**: the arena tick path passes
  `max_proposals=max_proposals` directly instead of
  `max_proposals or None`, so an explicit 0 survives; the
  osint_campaign entry no longer does `max_entities or 300`
  into a 2000 clamp that swallowed the caller's value.

## Design decisions (no new registry key)

- **Coremind unbounded backoff — capped, not registered.** At
  `max_attempts=0` the dispatch retry loop slept `base *
  2**(attempts-1)` without bound. The sleep is now capped at a
  fixed `_DISPATCH_MAX_BACKOFF_S = 60.0`. Deliberately NOT a
  registered cap: 0 would mean "no ceiling" and reintroduce the
  unbounded sleep. The ceiling appears in the union scan as a
  `_MAX_` constant; `test_coremind_backoff_ceiling_is_not_a_cap`
  pins the would-be key absent.
- **Coding-loop `1 << 30` sentinel — named, not removed.** The
  loop for `max_iterations=0` now uses `_UNLIMITED_ROUNDS =
  1 << 30` with the termination proof in its comment: per-step
  draft budgets are finite (`min_budget` + shared `repair_pool`),
  re-plan happens at most once, and the review gate breaks after
  2 rounds — the sentinel is provably unreachable.

## Exclusions (with evidence)

**Legacy constants proved not to be caps** (148 slice-19-shape:
39 imported / 29 same-name-only / 80 truly unused; union-only
87: 5 / 47 / 35 — see classification above): dead constants
only re-exported through `__init__.py`; stale legacy defaults
whose live enforcement already goes through a `caps.py` table
or another env knob (wire `MAX_SEND_POINTS_PER_PACKET`,
show `MAX_EVENTS` / `MAX_POSED`, media-edit `MAX_IMAGE_BYTES` /
`MAX_VIDEO_BYTES`, media-pipeline `DEFAULT_MAX_MB`, games
`IDLE_ROOM_TTL`, failures-module `_MAX_FAILURES = 0` via
`NM_CORE_FAILURES_MAX_ENTRIES`); same-named constants defined
independently per module; game-tuning constants. Pinned in
`tests/test_caps_slice28.py` as `EXCLUDED_BUT_KEY_REGISTERED`
for the already-registered cases.

**Platform / standard limits** — 0 = unlimited would produce
invalid calls/values: `personal_commands.BOTFATHER_MAX_COMMANDS
= 100` / `BOTFATHER_MAX_DESCRIPTION = 256`,
`tgbot_buttons.CALLBACK_DATA_LIMIT = 64`,
`vcf._MAX_DIGITS = 15` (E.164 maximum).

**Game tuning / geometry / distribution parameters** — 0 breaks
spawn/render math or collapses a random range: laser `MAX_X` /
`MAX_Y` (world geometry), `SHIP_HEALTH_MAX` /
`ASTEROID_HEALTH_MAX` (stat ceilings), `ASTEROID_VEL_MAG_MIN` /
`MAX`, `ASTEROID_MAX_RADIUS`, `PARTICLE_SPAWN_MIN` / `MAX`,
`PARTICLE_LIFE_MIN` / `MAX`, `PARTICLE_MAX_X_VEL` /
`PARTICLE_MAX_Y_VEL`. Only `MAX_NUM_BULLETS` /
`MAX_NUM_ENEMIES` are genuine count caps.

**Timeouts / durations / TTLs / rates** (prior-slice precedent):
`tools.audio._TTS_TIMEOUT`, `tools.git._DEFAULT_TIMEOUT`,
`tools.shell._PROBE_TIMEOUT`, `tools.web.SEARCH_TIMEOUT`,
`social/chat/webnav._SCROLL_MAX_PX_S` (scroll rate),
`tools.proxy_rotation._QUARANTINE_CAP` (backoff ceiling in
seconds; 0 would disable quarantine or imply unbounded
quarantine, so no safe unlimited representation).

**Stale display only:** `community/group_economy.py:
DAILY_STREAK_CAP = 25` — the live cap is per-group
`daily_streak_cap`, default `None` = unlimited, enforced in
`social/chat/group_surface.py`; the constant only feeds a stale
display string in `social/site.py` saying "up to +25". Not
converted; the display inconsistency is a leftover (see below).

**Left excluded for now:** arena researcher
`NM_ARENA_RESEARCHER_DEDUPE_DAYS`, `NM_ARENA_TICK_BUDGET_S`,
`NM_ARENA_SURVEY_BUDGET_S`, `NM_ARENA_RESEARCHER_HOURS`
(durations/windows/cadences with tripwire clamps; slice 22
documented them), `DEFAULT_SOTA_ORGANS = 2` (enforced/default-arg,
not legacy), OSINT graph `max_steps` (200) and `time_budget`
clamps, and the resolver-wide `limit or 8` semantics in
`media/resolver.py` (contained at the picklist call site only).

## Wiring

- `CAP_OWNER_MODULES` (`nomorals/tools/core_surfaces.py`): +23
  entries — agents 4 (`checkpoints`, `osint_telegramdb`,
  `reverse.engine`, `pumpdesk.firehose`), arena 1
  (`arena_researcher.rank`), games 2 (`case_bank.constants`,
  `laser.constants`), media 2 (`picklist`, `media_pipeline`),
  characters 1 (`characters.learn`), tools 4 (`filesystem`,
  `giftcard`, `music`, `voice_live`), social 9 (`live_edit`,
  `media_convert`, `progress_throttle`, `web`, `webnav`,
  `whatsapp_communities`, `engagement`, `metrics`,
  `wa_provisioner`). Modules that only use `take` / `tail` /
  `trim_inplace` / `cap_value` (`runtime_media`, `desk`,
  `case_bank/logic`, `laser/game`, `arena_researcher/loop`)
  need no owner entry.
- `_ENV_MAP` (`nomorals/core/config.py`): +44 `direct:` entries
  (all 45 keys minus `NM_MEDIA_IMAGE_MAX_WIDTH`, already
  present). Note: the first insertion attempt landed the
  entries in an earlier dict in the file (line ~2023) instead of
  `_ENV_MAP` (which starts at line 2092) because the insertion
  matched the first alphabetically-later key anywhere in the
  file; the 44 misplaced lines were removed and re-inserted
  inside `_ENV_MAP`, verified by importing `_ENV_MAP` and by
  the registry totals.
- `nomorals/agents/coremind.py` and `nomorals/agents/coding.py`
  carry 0-semantics / naming fixes but no new registration, so
  they are not owner modules.

## Tests

New `tests/test_caps_slice28.py` (36 tests): all 44 specs
registered with right defaults/areas/protective flags (the 45th
key, `NM_CHARACTERS_MAX_JOURNAL_ENTRIES`, is registration-only
and asserted separately with its resolver behaviour); every key
in `_ENV_MAP` with a `direct:` value; every owner module in
`CAP_OWNER_MODULES`; `cap_value` default / env / 0 for every key;
fresh-interpreter env probes at `default + 1` and at `0` for
every module constant (dotted attribute path for the
class-attribute `AlertPolicy.RELEASE_RECORDS_MAX`); behavioural
0 probes for the frida JS template, osint-graph event trim and
campaign entity clamp, checkpoints prune + untracked-bytes
store, firmware gzip peek, case-bank seen trim, laser fire,
arena researcher resolver, characters journal resolver, coremind
backoff ceiling, coding sentinel, context-pack signature lines,
filesystem read/write/range/search through the production
registry, giftcard scanline, media-pipeline downscale,
channeltexts `--limit 0`, control `{prev}` expansion, expression
weave, live-edit drop/retry, media-convert anim bounds,
progress-throttle routing, webshot recording ceiling, whatsapp
cross-post, engagement/metrics SQL LIMIT omission, and
wa-provisioner pairing attempts; exclusion lists asserted both
ways. 36/36 pass.

Three prior-slice exclusion tests failed on the branch because
slice 28 converted keys they had excluded — the established
precedent (slice 26/27) is to remove the converted entries with
a note: `NM_MEDIA_IMAGE_MAX_WIDTH` out of slice 20,
`NM_ARENA_RESEARCHER_MAX` out of slice 22 (excluded count
93 → 92), `NM_TOOLS_FILESYSTEM_MAX_READ_BYTES` /
`NM_TOOLS_FILESYSTEM_MAX_WRITE_BYTES` out of slice 23.

Prior cap tests updated to the new totals (799 → 844, 213 →
218, 230 → 249) and areas (agents 118 → 130, tools 32 → 42,
social 43 → 59, media 145 → 147, games 23 → 26, arena 1 → 2,
characters 0 → 1) in slices 13/19/20/21/22/23/24/25/26/27,
plus the slice-19 caps-view counts (844 header, `+804 more`,
844 shown at 0, `+842 more` at 2). Historical docstring
narratives were left as written.

Cap suites: **389 passed** (12 files: slices 6/13/19–28) in
~234s on the branch, exit 0, no failures. Baseline (s27
worktree at `52a07ba`, the 11 prior files): **353 passed** in
~41s, exit 0 — exactly the slice-27 count, so the branch total
is the baseline 353 + 36 new slice-28 tests, 0 failures.

## Wide-suite comparison

Method: the 42 touched source modules were grepped against the
test tree, then narrowed by test-file name to the 134 files that
directly exercise the touched areas. The 134 were run on the
branch in 25-file chunks (a single whole-list run would OOM the
6 GB cell, and an earlier attempt that accidentally collected
the whole `tests/` directory was killed and re-run with the
fixed chunk driver). Branch wide total: **2,894 tests — 2,770
passed, 117 failed, 7 skipped** (40 files with failures). The
40 failing files were then run on the clean baseline worktree
(`52a07ba`) in 10-file batches, and the failure *sets* were
diffed, not just the totals. Baseline (same 40 files): **949
tests — 824 passed, 122 failed, 3 skipped**.

Diff: 2 branch-only, 7 baseline-only.

- **Branch-only (2):**
  `test_play_picklist.py::TestSearchCandidates::test_dedupe` and
  `test_whatsapp_bootfix.py::RuntimeBootfixTests::
  test_stale_help_is_observed_never_answered`.
- **Baseline-only (7):** six `test_pass88_music_sources_open.py`
  tests plus `test_whatsapp_bootfix.py::RuntimeBootfixTests::
  test_help_answers_and_answers_again`.

All 9 diffs were re-checked by running the three files
(`test_play_picklist.py`, `test_whatsapp_bootfix.py`,
`test_pass88_music_sources_open.py`) together on the branch and
on the baseline: **both sides produced the identical failure
set** — `test_help_answers_and_answers_again` plus the same nine
`test_pass88_music_sources_open.py` failures — and
`test_dedupe` / `test_stale_help_is_observed_never_answered`
passed on both. The diffs are flakiness (grouping- and
timing-dependent: the two whatsapp-bootfix help tests flip
between runs, and the pass88 health-loop tests fail in
different counts run to run), not regressions from this slice.
The other 115 branch failures are byte-identical to baseline.

Net: after the recheck, the branch failure set equals the
baseline failure set. No regression from slice 28 remains in
the wide set.

## Boot probe

`NM_HOME`-isolated `python3 -m nomorals core caps` exits 0 and
prints `caps: 844 · unlimited: 218 · protective: 249`. Stderr
carries only the pre-existing mock-provider warning
(`NM_LLM_PROVIDER` unset — Devon on the scripted mock provider),
same as the baseline probe. This was a caps probe, not a full
boot: **"Devon: ready" was not observed and is not claimed**.

## Leftovers for later slices

- Other enforced constants outside this slice's ordered scope:
  media enforced remainder, core enforced remainder, codews,
  voice, storage, books, immune, api, llm, visuals, workspace,
  anime, archives, audio, hub, partner, stream, vision,
  characters, documents, health, maps, memory, etc. (union scan
  after: 502 total / 274 enforced / 228 legacy). The agents
  enforced remainder was checked: the 19 remaining union-enforced
  agents constants are already covered by slice-27 exclusions
  (timeouts, thresholds, failures modules, semaphore /
  no-unlimited cases).
- Truly-unused dead legacy constants (80 slice-19 + 35
  union-only): whether to delete them is a separate cleanup
  decision; this slice deletes none.
- Same-name-only legacy constants (29 slice-19 + 47 union-only):
  many are per-module `_MAX_FAILURES` or sibling codec/model
  constants already covered by caps tables.
- `community/group_economy.py: DAILY_STREAK_CAP` stale display
  in `social/site.py` ("up to +25" while the live cap is
  per-group with unlimited default).
- Arena researcher dedupe/tick/survey/hours resolvers and
  `DEFAULT_SOTA_ORGANS`.
- OSINT graph `max_steps` and `time_budget` clamps.
- Resolver-wide `limit or 8` semantics in `media/resolver.py`
  (contained at the picklist call site only).
- Any test files that OOM or fail identically on baseline are
  reported honestly in the wide-suite section, not hidden.
