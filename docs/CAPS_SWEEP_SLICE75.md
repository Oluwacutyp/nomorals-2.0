# Slice 75 — whole copyable commands across `runtime_group.py`

The split-`cmd()` defect slices 73–74 fixed on the gbackup surface:
a command head is backticked via `cmd()` but the rest of the command
sits outside the span, so copying it pastes an incomplete command.
Slice 74's sweep covered the `cmd(...) + f" …` / `cmd("/…") + " …`
patterns and found 9 further sites (11 spans). This slice re-ran the
sweep exhaustively over `nomorals/agents/partner/runtime_group.py`
and fixed **every remaining site of the same shape in that one file:
69 spans in 65 fix sites**, each with a pinning test.

Scope: split-`cmd()` spans in `runtime_group.py` only. No other file,
no other defect class.

## Sweep method

1. Regex over the file for `cmd("...")` / `cmd(f"...")` followed by
   `+` and a string literal (multi-line, catches continuations on the
   next line): **454 hits**.
2. Greps for the shapes the first regex misses: f-string
   continuations (`cmd(...) + f" …` with a variable), variable
   continuations (`cmd(...) + " " + var` — one real hit, `:21652`
   `/quests claim` + `quest_id`), and end-of-line `+` chains.
3. Every hit classified by hand: **defect** = the continuation is
   command arguments (a placeholder, a variable, a number, a
   subcommand word); **benign** = prose or separators
   (`" in my DM."`, `" — …"`, `" · "`, `" lists them."`), complete
   commands joined by a space (`cmd("/ttt") + " " + cmd("/connect4")`),
   or a complete command followed by prose
   (`cmd("/poll") + " lists them."`).
4. Every site was driven on the pristine base before fixing (probes
   in `~/workspace/cap-sweep-scratch/s75/probe*.py`) to prove it
   executes; the pinning test for each site drives the same path.

Re-sweep after the fix (same regexes): the only remaining
continuations are the benign shapes above — no split command
remains. The `cmd(...) + " " + var` shape has 3 remaining hits,
all `cmd("…") + " " + cmd("…")` (two complete commands, not a
split).

## Judgment call: usage summaries

Where a usage line enumerates several subcommands, the fix puts the
**first complete command** in one span and leaves the rest as prose
enumeration (e.g. `:7992` `/gsettings conflict off|crime|warfare`,
then `· conflict drops N · …`; `:8570` `/gsettings captcha mode
off|button|math|question`, then `· /gsettings captcha question add
Q|A|list|remove N|clear`). The remainder is not arguments of the
first command — it names other subcommands — so folding it into the
span would copy a non-command.

## Fix shape (same as slices 73–74)

Whole command in one `cmd()` span; trailing punctuation stays
outside the span; rendered text is otherwise unchanged. Example:

```python
# before
return "usage: " + cmd("/audit own") + f" {sub} <host|url|path>"
# after
return "usage: " + cmd(f"/audit own {sub} <host|url|path>")
```

`_card`-rendered paths produce HTML `<code>…</code>` (with
`<words>` → `&lt;words&gt;`); direct method calls / `handle_control`
returns are Markdown backtick spans (literal `<words>`). Each test
asserts in the form its drive returns, plus a negative assertion
that the split form is gone.

## Full site list (line = slice-74 base; command; surface)

| # | Line | Command (whole span after fix) | Surface / trigger |
|---|------|-------------------------------|-------------------|
| 1 | 305 | `/audit own {sub} <host|url|path>` | `_control_audit_own` usage |
| 2 | 1726 | `/repclear {user_id}` | join-warning no-button note |
| 3 | 1727 | `/repdismiss {rid}` | same note |
| 4 | 3163 | `/poll <question> \| <option> \| <option>` | empty poll list |
| 5 | 3222 | `/poll treasury grant @member 500 [reason]` | treasury usage, short tail |
| 6 | 3232 | same (identical source text) | treasury usage, no amount |
| 7 | 4708 | `/lookup provision telegramdb` | Telegram dossier Phone row, db absent |
| 8 | 6519 | `/lookup provision telegramdb` | provision low-disk refusal |
| 9 | 6570 | `/lookup provision telegramdb` | provision not-stocked line |
| 10 | 7982 | `/gsettings reputation public\|admins\|restricted\|off` | `_toggle` usage |
| 11 | 7992 | `/gsettings conflict off\|crime\|warfare` | `_toggle` usage (first cmd) |
| 12 | 8017 | `/gsettings boards daily sparks\|gems\|messages\|contributions\|gangs (or full board ids)` | `_toggle` usage (first cmd) |
| 13 | 8041 | `/gsettings roster off\|daily\|weekly [hour N]` | `_toggle` usage (first cmd) |
| 14 | 8064 | `/gsettings review off\|auto\|assisted\|manual` | `_toggle` usage (first cmd) |
| 15 | 8236 | `/gsettings slowmode 30s\|5m\|1h\|off` | `_toggle` usage |
| 16 | 8511 | `/gsettings captcha question add QUESTION\|ANSWER` | no captcha questions yet |
| 17 | 8521 | `/gsettings captcha question add QUESTION\|ANSWER` | add with empty answer |
| 18 | 8552 | `/gsettings captcha question list` | remove missing question |
| 19 | 8567 | `/gsettings captcha question add QUESTION\|ANSWER` | question usage (first cmd) |
| 20 | 8570 | `/gsettings captcha mode off\|button\|math\|question` | mode usage |
| 21 | 8571 | `/gsettings captcha question add Q\|A` | mode usage (second cmd) |
| 22 | 8680 | `/gsettings acceptance override username\|photo\|firstname\|lastname\|hygiene\|banned\|bots decline\|restricted\|kick\|default` | override usage |
| 23 | 8701 | `/gsettings acceptance whitelist add\|remove @name\|id` | whitelist usage |
| 24 | 9876 | `/webshot watch <url> [every 2h]` | no page-watches |
| 25 | 10142 | `/owner deputy add\|remove <group key> <id>` | deputy grammar |
| 26 | 10168 | `/owner rebind <platform> <new id> <seal passphrase>` | rebind grammar |
| 27 | 10698 | `/gsettings system output on` | `_ghealth_refresh` unclaimed error |
| 28 | 11176 | `/gbackup schedule <g1> <off\|daily\|weekly> [hour N] [keep N]` | `_gbackup_usage` |
| 29 | 11350 | `/community member link <g1\|key> <member-id> <platform> <platform-user-id>` | `_community_usage` |
| 30 | 11353 | `/community member unlink <g1\|key> <member-id> <platform>` | `_community_usage` |
| 31 | 11357 | `/community arm [post\|mirror] \| disarm [post\|mirror] \| status` | `_community_usage` |
| 32 | 11887 | `/community member add {key} <name>` | empty member list |
| 33 | 13236 | `/rminactive [days]` | console cleanup grammar card |
| 34 | 15190 | `/captcha verify <id>` | captcha usage |
| 35 | 15563 | `/raidactiontime <seconds>` | raid-action-time usage |
| 36 | 16391 | `/gsettings roster off\|daily\|weekly [hour N]` | "I didn't follow" error |
| 37 | 1726–27 | see 2–3 | |
| 38 | 17329 | `/tag {label} <words>` | reply /tag to a member with no tag |
| 39 | 18575 | `/fban {fed.id} @member` | not a fed admin (auto fed) |
| 40 | 18664 | `/funban {fed.id} @member` | fed ban stays on unban |
| 41 | 19176 | `/fedjoin {fed.id}` | newfed creation line |
| 42 | 19177 | `/fedadmin {fed.id} add @member` | same line |
| 43 | 19368 | `/fban {fed.id} @member [reason]` | fban no-target prompt |
| 44 | 19436 | `/funban {fed.id} @member` | funban no-target prompt |
| 45 | 19545 | `/fedadmin {fed.id} add\|remove @member` | fedadmin no-target prompt |
| 46 | 19602 | `/fedleave {fed.id}` | fedauto status |
| 47 | 19992 | `/report <id> warn\|mute\|ban\|dismiss` | report review verbs |
| 48 | 20725 | `/gsettings system output on` | `_economy_gate` refusal |
| 49 | 21652 | `/quests claim {quest_id}` | quests ready line |
| 50 | 22516 | `/gsettings exchange on` | exchange-off refusal |
| 51 | 22523 | `/gsettings exchange pool <sparks>` | exchange-closed refusal |
| 52 | 22749 | `/gsettings conflict crime\|warfare` | conflict refusal |
| 53 | 23732 | `/gang create <lifestyle> <name>` | bad-lifestyle usage |
| 54 | 23752 | `/gang join` | gang-formed lead |
| 55 | 23803 | `/gang create <lifestyle> <name>` | no gangs yet |
| 56 | 23834 | `/gang {head} @member` | promote/demote no-target usage |
| 57 | 24068 | `/gang hq build` | HQ-claim success |
| 58 | 24211 | `/gang armory store <item>` | armory list empty |
| 59 | 24214 | `/gang armory draw <item>` | same armory-list output |
| 60 | 24252 | `/gang armory store <item>` | armory grammar |
| 61 | 24270 | `/gang redeem {code}` | claim-code line |
| 62 | 24282 | `/gang code` | redeem bad-code refusal |
| 63 | 24345 | `/gang create <lifestyle> <name>` | not-in-a-gang fallthrough |
| 64 | 24662 | `/war declare <gang>` | war peace card |
| 65 | 25727 | `/buyproperty public <district> <tier>` | buyproperty usage |
| 66 | 26025 | `/auctions start <property id> <start price> [hours]` | auctions start usage |
| 67 | 26109 | `/auctions start <property id> <start price> [hours]` | no auctions live card |
| 68 | 26161 | `/mortgage borrow <property id> <amount>` | mortgage borrow usage |
| 69 | 26219 | `/mortgage repay <mortgage id> <amount>` | mortgage repay usage |

Notes on individual sites:

- **:1726–1727 (rep note) — likely dead code.** The note branch
  runs only when `buttons_from_spec` returns `[]`, but that
  function always returns a non-empty row for a non-empty spec
  (verified empirically). No existing test reached the note. The
  spans were fixed anyway (same shape) and pinned with a test that
  stubs `buttons_from_spec` to `[]`, the condition the branch was
  written for. Whether the branch itself should be removed is a
  separate call — out of scope here.
- **:3222 / :3232** are the identical source text in two branches;
  the fix replaces both (count asserted = 2 in the fix script).
- **:10698 vs :20725** are the identical span text in two different
  contexts (ghealth refresh error vs economy-gate refusal); each was
  fixed and pinned from its own drive.
- **:23803 vs :24345** render the same span from different drives
  (`/gang list` with no gangs vs bare `/gang` not in a gang); each
  has its own test.
- **:24211 / :24214** share one drive (`/gang armory` with an empty
  armory); one test asserts both spans.
- **:24270** — the claim code is random per drive; the test parses
  it out of the output and asserts the span contains that code.
- **:23834** fires only when promote/demote is given an
  unresolvable target (`/gang promote @nobody`); bare `/gang
  promote` falls through to the gang card instead.
- **:19545** fires on `/fedadmin <fed> add 2h`: `2h` looks like a
  duration, so the resolver finds no named target.
- **:21652** — the quest window is live-clocked: the test stamps
  activities with real `time.time()` (the frozen `MIDDAY_TS` falls
  outside the window).
- **:4708** — the Telegram dossier branch (phone empty, db_state
  absent); the test stubs the live-web rungs, as the file's other
  dossier tests do.

## Tests

62 new pinning tests, one per span (paired spans share a drive):
`tests/test_security_audit.py` (1), `test_group_reputation.py`
(1), `test_group_rhythm.py` (2), `test_telegram_communities.py`
(2), `test_group_p5_layer.py` (1), `test_fedban.py` (7),
`test_group_conflict.py` (12), `test_member_lookup.py` (1),
`test_telegramdb_provision.py` (2), `test_group_joinpipe.py`
(15), `test_webshot_owner.py` (3), `test_group_health.py` (1),
`test_group_backup.py` (1), `test_group_escalation_console.py`
(1), `test_group_roster_diff.py` (1),
`test_group_moderation_commands.py` (1), `test_report_appeal.py`
(1), `test_group_economy_system.py` (2), `test_group_exchange.py`
(2), `test_group_real_estate.py` (5).

Every new test was verified to **fail on the pristine base**
(`c992111`): the 62 tests were copied into a detached base
worktree and run there — 62 failed, 0 passed.

## Before / after test numbers (21 affected files)

Baseline (pristine base `c992111`): **8 failed, 604 passed,
3 skipped** (615 total, 734.65 s).
After: **8 failed, 666 passed, 3 skipped** (677 total, 764.88 s).
The 8 failures are the identical pre-existing set in both runs
(see below); the +62 are exactly the new pinning tests, all
passing.

| File | Before | After |
|------|--------|-------|
| test_group_backup.py | 32 passed | 33 passed |
| test_group_rhythm.py | 24 passed | 26 passed |
| test_group_reputation.py | 25 passed, 1 failed | 26 passed, 1 failed |
| test_group_p5_layer.py | 31 passed | 32 passed |
| test_fedban.py | 22 passed | 29 passed |
| test_fedban_slice3.py | 40 passed | 40 passed |
| test_group_conflict.py | 26 passed, 4 failed | 38 passed, 4 failed |
| test_member_lookup.py | 44 passed, 1 failed | 45 passed, 1 failed |
| test_telegramdb_provision.py | 9 passed, 3 skipped (duckdb not installed) | 11 passed, 3 skipped |
| test_group_joinpipe.py | 38 passed | 53 passed |
| test_webshot_owner.py | 25 passed | 28 passed |
| test_group_health.py | 32 passed | 33 passed |
| test_group_escalation_console.py | 21 passed | 22 passed |
| test_group_roster_diff.py | 42 passed | 43 passed |
| test_group_moderation_commands.py | 10 passed | 11 passed |
| test_report_appeal.py | 53 passed | 54 passed |
| test_group_economy_system.py | 16 passed | 18 passed |
| test_group_exchange.py | 21 passed | 23 passed |
| test_group_real_estate.py | 27 passed, 2 failed | 32 passed, 2 failed |
| test_telegram_communities.py | 48 passed | 50 passed |
| test_security_audit.py | 18 passed | 19 passed |

Pre-existing failures, identical before and after (unrelated to
this defect — decorative-font assertion mismatches and unrelated
behaviour):

- `test_group_reputation.py::test_flag_command_confirm_flow`
  (expects plain "Flag proposal", card renders it in a decorative
  font)
- `test_group_conflict.py::test_police_ordinary_play_never_escalates`
- `test_group_conflict.py::test_runtime_conflict_commands_render`
  (the bare `/gang` card shows the gang name only in a fancy-unicode
  title, so the plain-name assertion fails — the *create* lead line
  does carry the plain name; that path is pinned by slice 75)
- `test_group_conflict.py::test_runtime_feed_posts_drop_and_claim_settles`
- `test_group_conflict.py::test_persona_guardrail_untouched`
  (digest mismatch)
- `test_member_lookup.py::_LookupRuntimeTests::test_phone_from_devon_addcontact_record`
  (phone-from-addcontact not shown in the dossier)
- `test_group_real_estate.py::test_handlers_property_map_balance_and_rent`
  and `::test_handlers_auction_buttons_and_bid` (expect plain
  "Property bought" / "Bid placed", card titles render in a
  decorative font)

## Neighbours

`test_presentation_architecture.py` (13 pre-existing failures per
slices 73/74) plus `test_craft_surface.py`,
`test_owner_broadcast.py`, `test_fedban_slice3.py`,
`test_group_gangs36.py`, `test_group_cleanup.py`,
`test_captcha.py`, `test_group_surface.py`,
`test_groups_command.py`, `test_group_presentation.py` were run on
the pristine base and after the fix: **27 failed, 253 passed in
both runs, failure set identical** — 13 in
`test_presentation_architecture.py` (the same 13 slices 73/74
recorded), 13 in `test_captcha.py`, 1 in
`test_group_presentation.py` (`test_send_control_reply_unpacks_actionable`).
No new neighbour failures.

## Boot

`python -m nomorals doctor` in an isolated `NM_HOME` (fresh temp
dir), venv `~/.venv-s10`: **exit 0** (~4.5 min). Output:
`NoMorals Core 0.1.0 profile=workstation`; database fresh
(`schema v0 (latest v96, 96 pending, read-only)`, 0 tables,
integrity ok); executor 3 process workers, pools on; disk 99.7 GB
free. `doctor` does not print "Devon: ready" and none is claimed
here. Warnings as on a fresh home: no LLM provider configured
(scripted mock provider), native accelerators not built
(pure-Python fallback), some optional packages/binaries absent
(yt-dlp, torch, transformers, llama-server, JDK/Ghidra/unblob/
frida/gdb not provisioned).

## Ruff

`ruff check` on `runtime_group.py` + the 20 touched test files:
**86 errors before, 86 errors after**, identical per-file counts
(all pre-existing: 56 in `runtime_group.py`, the rest import
sorting / unused imports in tests). One new finding introduced by
an early draft of a test (f-string without a placeholder) was
fixed before committing, returning the count to baseline.

## Leftovers

- The `:1726–1727` rep-note branch looks unreachable in production
  (see above) — removing it, if intended, is a separate decision.
- Live-box proof is still owed for everything here (Telegram/
  WhatsApp taps on the user's box); all verification above is this
  VM only.
