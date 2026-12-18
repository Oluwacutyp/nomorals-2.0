# CAPS sweep — slice 74: third split-`cmd()` sibling, the "no backups" row

Slice 73 fixed two of the three split-`cmd()` siblings in the group-backup
surface; this slice fixes the third, the one it recorded as a leftover at
`runtime_group.py:12323`: the "no backups on file yet" row in
`_gbackup_list`. Same defect, same one-line fix, same test style.

## Verdicts at a glance

| Check | Result |
|---|---|
| Defect confirmed on pristine base (probe) | yes — row renders `` `<code>/gbackup export</code> g1` `` |
| Fix | whole command in one `cmd()` span; sentence period stays outside |
| New test fails on pristine base | yes (detached base worktree at fc96fb8) |
| `tests/test_group_backup.py` | 31/31 before → 32/32 after |
| Neighbours (craft_surface, owner_broadcast, presentation_architecture, telegram_communities) | 128 passed / 13 failed before and after; failure set identical (all 13 pre-existing, all in `test_presentation_architecture.py`) |
| `ruff check` on touched files | 56 pre-existing findings before and after (same set, only line numbers shifted +1) |
| Boot check (`python -m nomorals doctor`, isolated NM_HOME) | exit 0 |
| Scope | the one line only; further siblings listed as leftovers, not fixed |

## 0. What the line does

`_gbackup_list` (`nomorals/agents/partner/runtime_group.py`, ~12322) renders
one group's backups, newest first. When `list_backups` returns nothing,
`rows` is empty and the method appends a single guidance row telling the
owner how to make a first backup:

```python
rows.append("no backups on file yet — " + cmd("/gbackup export") + " "
            f"{token} makes one now.")
```

`cmd()` (`nomorals/social/chat/typography.py:450`) wraps its argument in one
backtick span, rendered as `<code>…</code>` on Telegram. Here only the head
`/gbackup export` was inside the span and the group token (`g1`) sat
outside it, so copying the span pasted an incomplete command — the same
defect slice 51 fixed in the restore preview and slice 73 fixed in the
list-note verbs and the schedule unknown-word error.

## 1. Baseline evidence (pristine base fc96fb8)

Probe `~/workspace/cap-sweep-scratch/s74/probe_empty_list.py` drives
`/gbackup g1` (no backups on file) through the `test_group_backup.py`
harness (`_bare_runtime` + seeded `GroupSurface`, owner DM). Log:
`~/workspace/cap-sweep-scratch/s74/probe_before.log`.

Base reply (row + note):

```
💾 <b>Backups — telegram-bot:-100111</b>

<b>Backups</b>
no backups on file yet — <code>/gbackup export</code> g1 makes one now.

<i>schedule: off, keeping the newest 7 · export: <code>/gbackup export g1</code> · restore: <code>/gbackup restore g1 &lt;id&gt;</code> · delete: <code>/gbackup delete g1 &lt;id&gt;</code></i>
```

Probe checks on the base:

- row present: True (the empty-list path executes)
- split span present (`<code>/gbackup export</code> g1`): **True**
- whole span present (`<code>/gbackup export g1</code>`): True — but only
  because the card note below the row already carries it (slice 73), so
  the new test scopes its assertions to the row line, not the whole card.

## 2. Fix (production, same shape as slice 73)

`nomorals/agents/partner/runtime_group.py`, `_gbackup_list`, the
`if not rows:` branch:

```python
# before
rows.append("no backups on file yet — " + cmd("/gbackup export") + " "
            f"{token} makes one now.")

# after
rows.append("no backups on file yet — "
            + cmd(f"/gbackup export {token}")
            + " makes one now.")
```

The whole command `/gbackup export <token>` now sits in one `cmd()` span.
The sentence's trailing period stays outside the span: it follows
"makes one now", not the command, so a paste carries no stray period.
No cap or limit is touched by this change.

After the fix the row renders:

```
no backups on file yet — <code>/gbackup export g1</code> makes one now.
```

Probe after: row present True, split span present **False**, whole span
present True (`~/workspace/cap-sweep-scratch/s74/probe_after.log`).

## 3. Tests

New test in `tests/test_group_backup.py`, same style as slice 73's
`test_list_note_carries_whole_copyable_commands`, placed directly after it:
`TestGroupBackupHandleControl::test_empty_list_row_carries_whole_copyable_command`.
It replays `/gbackup g1`, extracts the line containing
"no backups on file yet", and asserts:

- `<code>/gbackup export g1</code>` is in the row,
- `</code> g1` is not in the row (no split span),
- the row still ends with `makes one now.` (punctuation preserved).

Pin check: the test was run against a detached base worktree at fc96fb8
with only the new test file copied in. It fails there with the exact
split row as evidence:

```
AssertionError: '<code>/gbackup export g1</code>' not found in
'no backups on file yet — <code>/gbackup export</code> g1 makes one now.'
```

## Test numbers

Shared venv `~/.venv-s10`, `TMPDIR=~/workspace/cap-sweep-scratch/s74/tmp`.

`tests/test_group_backup.py`:

| Run | Passed | Failed |
|---|---|---|
| Before (base fc96fb8) | 31 | 0 |
| After | 32 | 0 |

Neighbours slice 73 used (`test_craft_surface.py`,
`test_owner_broadcast.py`, `test_presentation_architecture.py`,
`test_telegram_communities.py`), 141 tests total:

| File | Tests | Before | After |
|---|---|---|---|
| `test_craft_surface.py` | 19 | 19 passed | 19 passed |
| `test_owner_broadcast.py` | 23 | 23 passed | 23 passed |
| `test_presentation_architecture.py` | 51 | 38 passed / 13 failed | 38 passed / 13 failed |
| `test_telegram_communities.py` | 48 | 48 passed | 48 passed |
| **Total** | **141** | **128 passed / 13 failed** | **128 passed / 13 failed** |

The 13 failures are all pre-existing in `test_presentation_architecture.py`
and were verified by set, not just by count: the sorted FAILED lists from
the base run and the after run diff empty
(`~/workspace/cap-sweep-scratch/s74/neighbours_before_failed.txt` vs
`neighbours_after_failed.txt`). The failing tests: 2 `HintGuardTests`,
4 `RiddleLiveEditTests`, 1 `DeclaredActionTests::test_schedule_not_found`,
1 `TapPlumbingTests::test_userbot_callback_stamps_tapped_message_id`,
1 `MenuFamilyGuardTests::test_whatsapp_menu_plain_stamped_framed`,
4 `SlotsLiveSessionTests`. Full logs:
`neighbours_before.log`, `neighbours_after.log`.

## Ruff

`ruff check nomorals/agents/partner/runtime_group.py tests/test_group_backup.py`:

- Before: 56 errors (pre-existing).
- After: 56 errors — the identical set; the diff between the before/after
  outputs is only line numbers shifting +1 below the fix. No finding
  touches the changed lines. Logs: `~/workspace/cap-sweep-scratch/s74/ruff_before.txt`,
  `ruff_after.txt`.

## Boot check

`python -m nomorals doctor` in an isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s74/doctor-home`, fresh temp dir),
log `~/workspace/cap-sweep-scratch/s74/doctor.log`:

- **Exit code 0.**
- Prints `NoMorals Core 0.1.0 profile=workstation`, a fresh database
  (`schema v0 (latest v96, 96 pending, read-only — nm doctor --migrate applies),
  0 tables, integrity ok`), `disk: 99.9GB free`, executor `3 process workers,
  pools on`. It does **not** print "Devon: ready" — `doctor` is not the boot
  path, so no ready claim is made from it.
- Warnings in the log are environmental, not from this slice: no LLM
  provider configured (scripted mock provider), native `.so` libraries not
  built (pure-Python fallbacks), and 8 of 22 reverse-engineering engine
  rungs unprovisioned on this machine (Temurin JDK, Ghidra, unblob,
  binwalk, tshark, frida, gdb — all provision-on-demand).

## Leftovers (pre-existing, out of scope — this slice is the one line only)

A grep sweep of `runtime_group.py` for the same shape — `cmd("…")` followed
by `+ f" {arg}` or `+ " <arg>` where the continuation is a command argument,
not prose — found further siblings. Each backticks only the command head,
so copying the span pastes an incomplete command. Not fixed here, per the
slice brief; the sweep covered the `cmd(...) + f" …` and
`cmd("/…") + " …` patterns and may not be exhaustive.

| Line(s) | Current shape | Whole command should be |
|---|---|---|
| 305 | `cmd("/audit own") + f" {sub} <host\|url\|path>"` | `/audit own add\|remove <host\|url\|path>` (usage string) |
| 1726–1727 | `cmd("/repclear") + f" {user_id} …` and `cmd("/repdismiss") + f" {rid} …` in one card note | `/repclear <user_id>`, `/repdismiss <rid>` (prose "clears a hold / dismisses this warning here" stays outside) |
| 3163–3164 | `cmd("/poll") + " " + "<question> \| <option> \| <option>"` | `/poll <question> \| <option> \| <option>` |
| 3222–3223, 3232–3233 | `cmd("/poll treasury grant @member") + " " + "500 [reason]"` (two occurrences) | `/poll treasury grant @member 500 [reason]` |
| 11887 | `cmd("/community member add") + f" {key} <name>."` | `/community member add <key> <name>` (trailing period outside) |
| 17329 | `cmd("/tag") + f" {label} <words> …"` | `/tag <label> <words>` |
| 18664 | `cmd("/funban") + f" {fed.id} @member."` | `/funban <fed.id> @member` (trailing period outside) |
| 19176–19177 | `cmd("/fedjoin") + f" {fed.id} …` and `cmd("/fedadmin") + f" {fed.id} add @member."` | `/fedjoin <fed.id>`, `/fedadmin <fed.id> add @member` |
| 23834 | `cmd("/gang") + f" {head} @member"` | `/gang <head> @member` (usage string) |

With this slice, the three siblings slice 73 named in the gbackup surface
are all fixed: the list note, the schedule unknown-word error, and now the
"no backups" row.

## Files changed

- `nomorals/agents/partner/runtime_group.py` — one line: whole export
  command in one `cmd()` span in the empty-list row of `_gbackup_list`.
- `tests/test_group_backup.py` — one test pinning the whole span in that row.
- `docs/CAPS_SWEEP_SLICE74.md` — this doc.
