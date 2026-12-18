# CAPS sweep — slice 48: neighbour test failures

Branch: `feat/games-classes-improve-slice48`, base `4c8d817` (slice 47 head).
Worktree: `~/workspace/nomorals-2.0-gc-s48`. Scratch/probes:
`~/workspace/cap-sweep-scratch/s48/`.

## Verdicts at a glance

| # | Item | Verdict |
|---|------|---------|
| 1 | test_output_style_adaptive ×7 | Fixed — deterministic code/test drift on the pristine base, NOT order-dependent (the "3–4, order-dependent" premise did not hold: all 7 fail alone). 3 production-side fixes + 4 stale-expectation test repairs, each evidenced below. |
| 2 | test_output_design WhatsApp help-menu | Fixed — test-side substring bug; production menu was already correct. |
| 3 | test_models_provision whisperx | Fixed — production bug: `_cached_detect` keyed by `id()`; a freed detector's id is reused by the next lambda, so a stale cached `False` answered for a patched `True` detector. Order-dependent (fails only in the full-file run). |
| 4 | test_helpdesk ×16 with test_chat_jobs* | Fixed — production bug: `helpdesk._DOCS_CACHE` built under the tour test's patched `CONTROL_COMMANDS` (20 fake kinds) and never invalidated. Genuinely order-dependent (16 fail only when test_chat_jobs.py runs first). |

## 1. test_output_style_adaptive — 7 failures, all deterministic on base

Baseline (pristine base, alone): **7 failed, 14 passed** (21 total).
Reproduce: `TMPDIR=~/workspace/cap-sweep-scratch/s48/tmp ~/.venv-s10/bin/python -m pytest tests/test_output_style_adaptive.py -p no:cacheprovider`
Each failing test was also run individually (`-k <name>`) — all 7 fail
alone, so there is no shared-state leak and no test-order effect here.
The failures are four separate code/test drifts:

### 1a. Game buttons — `test_game_without_declared_actions_gets_none` (+ S1 tests)

`adaptive_buttons_for(output_kind="game", payload={"game": "trivia"})`
returned the family keyboard `[[("🎮 Games", "game list"),
("🏆 Leaderboard", "game leaderboard")], [("🏠 Home", "menu")]]`;
the test asserted `None`.

Root cause: the test encodes the pre-`d200cac` (2026-12-11) contract.
`d200cac` added `_game_family_buttons` with the deliberate doctrine
"a game-kind output never ships buttonless", pinned by the PASSING
`tests/test_contextual_buttons_live.py::test_game_family_fallback_never_ships_buttonless`
and `test_every_kind_earns_contextual_buttons`. The family strip is the
game family's own views (user rule: buttons correspond to the thing
displayed *or its family*), not the deleted Rematch fallback the test
was written against. **Test-side fix:** the test (renamed
`test_game_without_declared_actions_gets_family_nav`) now pins the
family keyboard, with the supersession recorded in its comment.
Same root cause fixed the 5 S1 failures in
`tests/test_hardcoded_buttons_fix.py` (baseline 5 failed / 47 passed):
`test_no_actions_*`, `test_no_payload_*`,
`test_declared_all_over_budget_*` now expect the family keyboard;
`test_declared_actions_render` and
`test_kind_none_falls_through_to_settle_pattern` now include the
Home row the shared style layer appends. The stale sentence in
`_game_buttons`' docstring ("when actions were declared but none
survive, the reply ships NO buttons") was corrected to describe the
current dispatcher fall-through (patterns → family navigation).

### 1b. Scheduler — `test_scheduler_run_tool_no_raw_json`

`Scheduler.__new__(Scheduler)` + `_run_tool` died with
`AttributeError: 'Scheduler' object has no attribute 'tool_grant_mode'`
— `grant_for_tool` (scheduler.py:1621) and `grant_for_command` (1642)
read the attribute directly, while the same attribute is already read
defensively elsewhere in the file (`getattr(self, "tool_grant_mode",
"minimal")`, line 5991). **Production fix:** both reads now use
`getattr(self, "tool_grant_mode", "minimal")` — the documented
default, so a partially-constructed Scheduler behaves exactly like a
default-constructed one. No test change.

### 1c. Tool reply — `test_tool_reply_no_raw_json`

`_tool_reply` now calls `_send_long_checked(..., title="proxy",
frame_title="proxy")` (Format sweep phase 3); the test's mock lambda
took only `(_p, _c, text)` and died with `TypeError: ... got an
unexpected keyword argument 'title'`. The test's named intent — never
a raw JSON blob — is unchanged. **Test-side fix:** the mock lambda
accepts `**_kw`, as the real `_send_long_checked` does. Same class as
the file's documented `_nav_edit` precedent (test-wrong /
production-right).

### 1d–f. Notifier ×3 — `test_scheduled_push_gets_adaptive_buttons`,
### `test_push_without_kind_gets_explicit_no_buttons`,
### `test_redelivery_derives_job_from_title`

All three pushes were REFUSED with
`notifier: REFUSED push to non-owner target telegram-bot:123 —
owner_chats holds a third-person id`. Root cause: the 2026-12-06
destination validation reads `partner.owner_sender_ids`; the fixture
uses a bare `MagicMock()` for settings, so the attribute auto-creates
as a mock whose `str()` becomes a bogus owner id, making the owner-id
set non-empty and the real target "123" fail validation. Probe:
with `owner_sender_ids` set to `"123"` (or `""`) delivery succeeds
(`delivered=1`); unset, it is refused. **Test-side fix:** the
`_notifier` fixture seeds `owner_sender_ids = "123"`, so the target
validates as the owner's own DM.

Unmasked by the delivery fix, `test_push_without_kind_*` then failed
a second time: the push earned the briefing family strip
(News/Digest/Home) instead of explicit `[]`. That expectation encodes
the pre-2026-12-07 contract ("a bare kind used to mean explicitly
buttonless"); the kind map (`_KIND_OUTPUT_KINDS`) now deliberately
gives a briefing push its own kind's strip. **Test-side fix:**
renamed `test_push_without_kind_gets_family_buttons`, pins the
briefing family strip; the surviving intent (buttons come from the
push itself, never the last inbound command) is unchanged.

### 1g. Adapter — `test_command_result_gets_no_filler_strip`

The adapter attached a Game List / Game Quit / Game Join / List /
Help / Home strip to a `/game trivia` command result; the test
expected no keyboard. The strip comes from `content_buttons_for`
(owner rule 2026-12-07, "buttons everywhere"): the origin command's
own bare-runnable usage verbs + related commands + Home — every
button a real routable command, none a bare Retry of the origin.
Pinned by the PASSING
`tests/test_buttons_every_surface.py::test_every_command_origin_earns_a_strip`.
**Test-side fix:** the test now pins that derived strip (unsigned
callback bases) and asserts no bare origin re-run.

After: **21 passed** in test_output_style_adaptive.py;
**52 passed** in test_hardcoded_buttons_fix.py.

## 2. test_output_design — WhatsApp help-menu coverage

Baseline: **1 failed, 40 passed** (41 total).
`test_help_menu_coverage_matches_help_text` failed with
`menu dropped commands: ['slowmode', 'massreport', 'cleanup',
'rmdeleted', 'rminactive']` — the actual missing list was
`[bansender, boosters, cleanup, massreport, reactwipe, rmdeleted,
rminactive, slowmode, unbansender]` while
`WHATSAPP_UNSUPPORTED_KINDS` also lists `mute`, `tag`, `unmute`.

Root cause: the test's check `f"/{k}" in menu` is a substring match.
`/mute` matches inside `/mutechat`, `/unmute` inside `/unmutechat`,
`/tag` inside `/tagall` — all real supported commands on the surface.
The production menu correctly excludes exactly the unsupported kinds:
with exact token matching (`/{k}` followed by a non-command
character) the missing set equals `WHATSAPP_UNSUPPORTED_KINDS`
exactly. **Test-side fix:** the coverage check now uses a regex
with a `(?![a-z0-9_-])` guard. Production code untouched.

After: **41 passed**.

## 3. test_models_provision — whisperx inventory

Baseline: **1 failed, 26 passed** (27 total).
`test_whisperx_inventory_detail_names_token` fails only in the
full-file run (passes alone, and with its immediate neighbour);
deterministic in the full file (5/5 runs).

Root cause (production): `inventory()` reads `_cached_detect(name)`,
which keyed the cache `f"{name}@{id(detector)}"`. `id()` is unique
only among LIVE objects. An earlier test's `lambda: False` detector
was cached, freed at test teardown, and the inventory test's
`lambda: True` reused its id — the stale cached `False` answered
without the new detector ever running. Traced live with a pytest
plugin wrapping `_cached_detect`: the failing call was
`('whisperx@131121945699136', 'HIT', False, '->', False)` — a hit on
a key minted by a dead lambda. The tight sequence reproduces it
5/5: cache `lambda: False`, free it, patch `lambda: True` with no
allocation in between → same id → stale `False`.

**Production fix** (`nomorals/tools/models_provision.py`):
`_cached_detect` now keys by `(name, detector)` — the function object
itself. Holding it as a dict key keeps it alive, so a live entry's
key can never collide with a new detector, and a patched detector
still takes effect immediately (the `_detector` docstring's promise).
`_invalidate_detect_cache` handles tuple keys (plus the plain-name
keys `_detect_any` uses and legacy `"name@id"` strings), and the
`_DETECT_CACHE` annotation reflects the mixed key shapes. The fix
covers the single and batch paths alike (`provision_models`,
`verify_models`, `inventory` all read `_cached_detect`).

New regression test
`test_replaced_detector_is_consulted_not_stale_cache`: verified it
**fails on the pristine production code** and **passes on the fix**.

After: **28 passed** (27 + 1 new).

## 4. test_helpdesk ×16 with test_chat_jobs*

Baseline: test_helpdesk.py alone **30 passed**; with
`tests/test_chat_jobs.py` first, **16 failed** (61 total); reversed
order passes; with `tests/test_chat_jobs_slice37.py` first, 47 passed.
Reproduce:
`pytest tests/test_chat_jobs.py tests/test_helpdesk.py -q -p no:cacheprovider`
(the 16: 6× `test_fixture_queries_top1`, `test_accuracy_probe_report`,
`test_answer_how_structured_copyable`, `test_search_unlimited_and_empty`
(`assert 0 > 8`), `test_whatsapp_platform_filter`,
`test_detailed_help_search_fallback`, `test_suggest_for_related_then_group`,
`test_unknown_suggestions`, `test_search_buttons_match_display_and_home`,
`test_brain_help_and_tools_list_tools`, `test_cli_help_and_commands_search`).

Root cause (production): `helpdesk.command_docs()` cached docs built
from `control.CONTROL_COMMANDS` with no invalidation. The chain:
`TourCancelTest.test_tour_stops_early_on_cancel` patches
`CONTROL_COMMANDS` to a 20-entry stub (`cmd0..cmd19`) while
`_tour_all` probes them → `_tour_probe` → `detailed_help("cmd0")` →
unknown single word → `search_commands("cmd0")` →
`command_docs()` → `_build_docs()` reads the PATCHED table → the
20 fake docs are cached for the rest of the process. The `mock.patch`
context then restores the real table, but the cache never rebuilds.
Proven with a probe: after the tour test,
`len(helpdesk.command_docs()) == 20`, kinds `cmd0..cmd19`,
`search_commands("song") == []`.

**Production fix** (`nomorals/social/chat/helpdesk.py`):
`command_docs()` now fingerprints the source tables (key sets of
`CONTROL_COMMANDS`, `COMMAND_DETAILS`, `LIST_ONELINERS`,
`PUBLIC_COMMANDS`, `GAME_COMMANDS`, `GAME_ALIASES`, plus the
`LIST_GROUPS` structure) and rebuilds when the fingerprint changes;
the derived `_EMBED_CACHE` clears with the docs (its definition moved
above `command_docs` so the rebuild path can reach it). This also
fixes the production case the cache made wrong: a plugin registering
a command at runtime never appeared in helpdesk search until restart.
No change to the tour test — its `mock.patch` usage is legitimate.

New regression test `test_docs_rebuild_after_registry_patch`:
patches `CONTROL_COMMANDS` small, asserts 20 docs and empty search
under the patch, then asserts the full catalog (>100 docs) is
searchable again after the patch exits. Verified it **fails on the
pristine production code** and **passes on the fix**.

After: `test_chat_jobs.py + test_helpdesk.py` **61 passed**;
`test_chat_jobs.py + test_chat_jobs_slice37.py + test_helpdesk.py`
**79 passed**.

## Test numbers (baseline → after, pristine base 4c8d817)

| File / combination | Before | After |
|---|---|---|
| test_output_style_adaptive.py | 7 failed / 14 passed | 21 passed |
| test_output_design.py | 1 failed / 40 passed | 41 passed |
| test_models_provision.py | 1 failed / 26 passed | 28 passed (+1 new regression test) |
| test_helpdesk.py (alone) | 30 passed | 31 passed (+1 new regression test) |
| test_hardcoded_buttons_fix.py | 5 failed / 47 passed | 52 passed |
| test_chat_jobs.py + test_helpdesk.py | 16 failed (61 total) | 61 passed |
| test_chat_jobs.py + slice37 + test_helpdesk.py | — | 79 passed |
| 7 affected/neighbour files combined (style-adaptive, design, models-provision, helpdesk, hardcoded-buttons, contextual-buttons, buttons-every-surface) | — | 214 passed, 4 subtests passed |
| Scheduler grant files (registrars, unification, tool-registry-routine) | — | 68 passed |
| test_chat_jobs.py alone | 31 passed (1 timing flake observed in 1 of 5 runs — see leftovers) | 31 passed |

## Boot check

`python -m nomorals doctor` in an isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s48/boot-home`), `TMPDIR` pointed at
the scratch tmp: **exit code 0**. The doctor's tail lists capability
rungs; several are not provisioned on this machine (php-web, temurin-jdk,
ghidra-headless, unblob, binwalk, tshark, frida, gdb — all reported as
"provisions on demand" / probe-only, not boot failures). The doctor
does **not** print "Devon: ready", so that line is not claimed.

## Leftovers

- `tests/test_games_hardening.py::HiddenInfoTests::test_mafia_roles_never_reach_another_players_view`
  and `tests/test_audit_fix_agents.py::test_unified_due_jobs_persists_decisions`
  (FileNotFoundError for `jobs.json` in its pytest tmp dir) both fail
  on the pristine base too — verified by restoring the four production
  files to HEAD and re-running. Pre-existing, outside this slice's
  four items; not fixed here.
- `tests/test_chat_jobs.py` showed 1 failure in 1 of 5 runs (31 passed
  in the other 4) — a timing-sensitive cancel test flake under load,
  not a deterministic failure; not chased.
- Running the games tests writes ghost-run JSON into
  `nomorals/games/data/ghosts/` in the worktree (test pollution, not
  part of this slice); removed before committing. A test run that
  writes into the repo tree rather than a tmp dir is itself a
  leftover worth a look.
- Live verification still owed on the user's box (unchanged from
  prior slices): nothing here needed a live Telegram/WhatsApp tap,
  but the button strips pinned in item 1 should be eyeballed in a
  real chat once.
