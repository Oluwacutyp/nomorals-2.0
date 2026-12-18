# CAPS sweep — slice 73: slice-51 leftover, split-`cmd()` gbackup hints

Branch: `feat/games-classes-improve-slice73`, base `8bbe362` (slice 72
head). Worktree: `~/workspace/nomorals-2.0-gc-s73`. Scratch/probes:
`~/workspace/cap-sweep-scratch/s73/` (probe, trace output, ruff
diff, doctor log, neighbour logs; a read-only detached worktree of
the pristine base at `s73/base-tree`, removed after use).

## Verdicts at a glance

| # | Hint | Verdict |
|---|------|---------|
| 1 | `runtime_group.py:12331–12333` (`_gbackup_list` card note: export / restore / delete hints) | Live — fixed (production): each verb now carries its token (and `<id>`) inside one `cmd()` span; covered by new test `test_list_note_carries_whole_copyable_commands` |
| 2 | `runtime_group.py:12455–12457` (`_gbackup_schedule` unknown-word error) | Live — fixed (production): the whole usage is one `cmd()` span; covered by new test `test_schedule_unknown_word_shows_whole_command` |

Both are the same defect slice 51 §2 fixed in the restore preview:
`cmd()` (`nomorals/social/chat/typography.py:450`) exists so a
command is "mono and copyable" — each single command must be marked
up so it can be copied on its own and pasted directly. Both hints
backticked only the command head and left the arguments outside the
copyable span, so copying the span pasted an incomplete command.

## 0. Locating the hints (line numbers moved since slice 51)

Slice 51 cited `runtime_group.py:12331–12333` and `12451` against
its base `01f904e`. Re-located on this base by searching for
`cmd("/gbackup`:

- Hint 1 is still at **12331–12333** (`_gbackup_list`):
  ```python
  card.note(f"{sched} · export: " + cmd("/gbackup export") + f" {token} · "
            + "restore: " + cmd("/gbackup restore") + f" {token} <id> · "
            + "delete: " + cmd("/gbackup delete") + f" {token} <id>"
  ```
  Rendered (probe): `export: <code>/gbackup export</code> g1 ·
  restore: <code>/gbackup restore</code> g1 &lt;id&gt; · delete:
  <code>/gbackup delete</code> g1 &lt;id&gt;`.
- Hint 2 moved to **12455–12457** (`_gbackup_schedule`, was 12451):
  ```python
  return (f"I didn't follow {words[i]!r} — " + cmd("/gbackup") + " "
          f"schedule {words[1]} daily [hour N] "
          "[keep N].")
  ```
  Rendered (probe): `I didn't follow 'frobnicate' — \`/gbackup\`
  schedule g1 daily [hour N] [keep N].`

## 1. Baseline evidence (pristine base 8bbe362)

Probe `~/workspace/cap-sweep-scratch/s73/probe_hints.py` drives both
paths through the `test_group_backup.py` harness (bare
`PartnerRuntime`, seeded `GroupSurface`) under `trace`:

- `/gbackup g1` → `_gbackup_list` note: lines 12331/12332/12333
  execute (counts 8/3/3).
- `/gbackup schedule g1 daily frobnicate` → unknown-word error
  branch: lines 12455/12456 execute (counts 2/1; line 12457 is the
  closing continuation line of the return statement, which `trace`
  does not count separately).

Both hints are **live and reachable**, not dead. What no test did:

- Lines 12331–12333 execute under two existing tests
  (`test_schedule_set_and_list_shows_it`, `test_delete_backup` call
  `/gbackup g1`), but **no test asserted the note's command spans**
  — the split shape was unasserted, not unexecuted.
- Lines 12455–12457 are reached by **no existing test at all**:
  the only schedule tests are `schedule g1 daily hour 3 keep 5`
  (valid) and `schedule g1 hourly` (bad cadence, refused before the
  word loop). `grep` over `tests/` confirms no other file drives
  `/gbackup schedule` or `/gbackup g1`.

Both new tests **fail on the pristine base** (run in the base
worktree with the new test file copied in — both FAILED), so they
pin the defect rather than passing vacuously.

## 2. Fix (production, same shape as slice 51 §2)

`nomorals/agents/partner/runtime_group.py` — whole command in one
`cmd()` span, nothing else changed:

```python
card.note(f"{sched} · export: " + cmd(f"/gbackup export {token}") + " · "
          + "restore: " + cmd(f"/gbackup restore {token} <id>") + " · "
          + "delete: " + cmd(f"/gbackup delete {token} <id>")
```

```python
return (f"I didn't follow {words[i]!r} — "
        + cmd(f"/gbackup schedule {words[1]} daily "
              "[hour N] [keep N]")
        + ".")
```

The trailing `.` stays **outside** the `cmd()` span: it is sentence
punctuation, and inside the span a paste would carry a stray `.`
onto `[keep N]`. The `<id>` placeholder stays inside the span, as
in the existing usage line (`cmd("/gbackup restore <g1> <id>")`,
line 11174).

Rendered after the fix (probe re-run):

- `export: <code>/gbackup export g1</code> · restore:
  <code>/gbackup restore g1 &lt;id&gt;</code> · delete:
  <code>/gbackup delete g1 &lt;id&gt;</code>`
- `I didn't follow 'frobnicate' — \`/gbackup schedule g1 daily
  [hour N] [keep N]\`.`

Post-fix trace counts: 12331: 7, 12332: 3, 12333: 2, 12455: 3,
12456: 1 (12457: 0, closing continuation line as before).

## 3. Tests

`tests/test_group_backup.py`, `TestGroupBackupHandleControl`, next
to the existing schedule/list tests, same harness:

- `test_list_note_carries_whole_copyable_commands` — `/gbackup g1`,
  asserts each verb's whole command in one `<code>…</code>` span in
  the note, and `</code> g1` absent from the note. The negative check
  is scoped to the note (`<i>…</i>` block): the "no backups" row in
  the same card still has the split shape (line 12323 — out of scope,
  see Leftovers), so a whole-card negative assertion would fail on
  that row, not on the fixed note.
- `test_schedule_unknown_word_shows_whole_command` —
  `/gbackup schedule g1 daily frobnicate`, asserts `didn't follow
  'frobnicate'` and `` `/gbackup schedule g1 daily [hour N] [keep
  N]` ``, and `` `/gbackup` schedule `` absent.

## Test numbers

| Run | Before (pristine base) | After |
|---|---|---|
| `tests/test_group_backup.py` | 29 passed, 0 failed | **31 passed, 0 failed** (+2 new) |
| New tests on the base | both FAILED (defect pinned) | both pass |
| Neighbours `test_craft_surface.py` + `test_owner_broadcast.py` + `test_presentation_architecture.py` + `test_telegram_communities.py` | 128 passed, 13 failed (141) | **128 passed, 13 failed (141) — identical failure set** |

The 13 neighbour failures are all in
`test_presentation_architecture.py` (HintGuard ×2, RiddleLiveEdit
×4, DeclaredAction ×1, TapPlumbing ×1, MenuFamilyGuard ×1,
SlotsLiveSession ×4), verified failing identically on the pristine
base — pre-existing, unrelated to gbackup (only a comment mentions
it), not a regression. Logs:
`~/workspace/cap-sweep-scratch/s73/baseline_neighbours.log`,
`after_neighbours.log`.

## Ruff

`ruff check` on the two touched files reports 56 errors, but the
base-vs-after diff (`ruff_base.txt` vs `ruff_after.txt`) shows the
**same violation set, only shifted +1 line** (the schedule edit
adds one net line; `runtime_group.py` 26932 → 26933 lines). No new
violation introduced by this slice; the file's pre-existing
violations are untouched.

## Boot check

`python -m nomorals doctor` in an isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s73/boot-home`): **exit 0**. The
line "Devon: ready" does **not** appear anywhere in the output
(doctor does not print it — not claimed). Doctor reports "NoMorals
Core 0.1.0 profile=workstation", database integrity ok, disk ok
(100.0 GB free). 8 ✗ rungs, the same environmental
provision-on-demand set as slice 51, none related to this slice:
`php-web`, `temurin-jdk`, `ghidra-headless`, `unblob`, `binwalk`
(probe-only, no binary channel), `tshark` (probe-only), `frida`,
`gdb`. Full log: `~/workspace/cap-sweep-scratch/s73/logs-doctor.log`.
(The isolated home reports schema v0 with 96 pending migrations,
read-only — that is the empty fresh home, not a regression.)

## Leftovers (pre-existing, out of scope — this slice is the two hints only)

- `runtime_group.py:12323` (`_gbackup_list`, "no backups on file
  yet" row): `cmd("/gbackup export") + " " f"{token} makes one
  now."` — the third sibling of the same split-`cmd()` shape.
  Deliberately not touched: the slice is the two named hints only.
  Same one-line fix applies when it gets a slice.
- The 13 pre-existing `test_presentation_architecture.py`
  neighbour failures listed above (HintGuard, RiddleLiveEdit,
  DeclaredAction, TapPlumbing, MenuFamilyGuard, SlotsLiveSession).
- The `ruff` violations pre-existing in `runtime_group.py` (56,
  mostly unsorted import blocks).

## Files changed

- `nomorals/agents/partner/runtime_group.py` — `_gbackup_list`
  note and `_gbackup_schedule` unknown-word error: whole command in
  one `cmd()` span.
- `tests/test_group_backup.py` — two new tests pinning the whole
  copyable command in each hint.
- `docs/CAPS_SWEEP_SLICE73.md` — this file.
