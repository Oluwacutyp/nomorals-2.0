# Caps sweep — slice 227: re-pin the no-LID self-chat pin (stale pin, not a production bug)

## What this slice did

Closes slice 226's leftover: `tests/test_whatsapp.py::SelfChatLidTests::test_lid_self_chat_unknown_when_bridge_reports_no_lid`,
the one failure left in `test_whatsapp.py` after slice 226 fixed the
burst-guard flake (42/1 → 44/0). Diagnosis (b) from the task brief —
**a stale pin, not a production bug** — proven by probe before any
edit. No production code touched. The test is re-pinned at the same
strength (same probe text, same setup) plus a new negative-control
test that pins the safe default the original test meant to pin.

Worktree `~/workspace/nomorals-2.0-gc-s227`, base `b6038538`
(slice 226 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s227/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The defect (verified on pristine base before fixing)

Reproduced on pristine base, target alone:

```
tests/test_whatsapp.py::SelfChatLidTests::test_lid_self_chat_unknown_when_bridge_reports_no_lid
    self.assertFalse(msgs[0].incoming)
E   AssertionError: True is not false
tests/test_whatsapp.py:432: AssertionError
```

Before counts: target 0/1; `tests/test_whatsapp.py` full 42/1
(the lid test only — slice 226's 5 guard failures are gone).

### The mechanism, read from the code and proven by probe

Two branches in `WhatsAppAdapter._dispatch` (`nomorals/social/chat/whatsapp.py`,
`own_message` branch) both fire on the test's event, and they answer
different questions:

- **Self-chat branch** (`:2315-2345`): `if not sent_by_me and
  self._is_self_chat(chat_id, chat_kind)` — delivers the turn with
  `self_chat` meta. `_is_self_chat` (`:1832-1859`) matches the chat
  against the account's own identities (phone JID or LID); its
  docstring pins the safe default: while neither identity is known
  (no status event yet, or a bridge that reports no LID) an `@lid`
  chat matches nothing.
- **Command branch** (`:2346-2383`, line 2351 is the `and
  _is_command_text(...)` condition slice 226 cited): `if not
  sent_by_me and kind in (GROUP, DM) and _is_command_text(text)` —
  delivers the turn with `owner_command` meta. It needs no identity
  at all: the `own_message` event itself is proof the paired
  account typed the message, and a registered command is an
  explicit summons. This is the documented 2026-11-08 truth fix
  (the comment at `:2267-2300`): commands typed as-him inside a
  contact's DM were dead silent before it, and the fix deliberately
  promotes a command in ANY DM or group. Pinned for groups by
  `tests/test_ownmsg_fix.py` (`owner_command` turns).

The probe (`~/workspace/cap-sweep-scratch/s227/probe.py`, worktree
`nomorals.__file__` asserted) on base, bridge reporting no `lid`:

| chat | text | `_is_self_chat` | delivered |
|---|---|---|---|
| `105382746195847@lid` (the test's LID) | `/help` | **False** | incoming, `owner_command`, **no `self_chat`** |
| same | `hi` | False | persist-only, `own_message` |
| same | `/notacommand` | False | persist-only, `own_message` |
| `998877665544332211@lid` (stranger) | `/help` | False | incoming, `owner_command`, no `self_chat` |
| stranger | `hi` | False | persist-only, `own_message` |
| phone JID (control) | `/help` | True | incoming, `self_chat` |

`_is_command_text("/help")` is True (`parse_control` verdict);
`"hi"` and `"/notacommand"` are False.

### Diagnosis: the test was the wrong side

The test's probe text is `/help` — a registered command — so it
never tested the safe default it claimed to pin; it tested the
command branch and lost to it. The evidence for production being
right:

1. **The safe default holds where it is actually the question.**
   `_is_self_chat` is False with no LID known, and the delivered
   turn carries no `self_chat` meta — the adapter never guesses
   the identity, exactly as the test's docstring demands.
2. **The command branch cannot distinguish the two @lid chats.**
   With no LID known, the unknown self-chat and a stranger's
   `@lid` DM are indistinguishable, and the branch treats both
   the same by design. Satisfying the old pin for command text
   would require the branch to carve out `@lid` chats — which
   would also silence commands typed in a stranger's `@lid` DM,
   contradicting the truth-fix contract.
3. **Silencing it would reintroduce the failure the truth fix
   closed.** An owner typing `/help` in the self-chat on an old
   bridge (no `lid` reported) would get no answer — dead silence
   for an explicit summons. The sibling tests already pin the
   safe default for the texts that actually exercise it:
   `test_stranger_lid_chat_stays_persist_only` uses `"hi"` and
   `test_group_kind_lid_chat_is_never_self_chat` uses `"gm all"`
   — both non-command.
4. **History cannot arbitrate** (both the lid class and the
   command branch arrive in the squashed `e6a9545e`, so no
   "it passed, then production broke it" reading is available),
   so the call rests on the surrounding code — and the
   surrounding code (the truth-fix comment, the `test_ownmsg_fix.py`
   pins, the class docstring's "recognise EITHER identity as the
   self-chat — and nothing else", which is about *recognition*,
   not command dispatch) supports the command branch.

So: **(b) stale pin.** Production is not changed; the test is
re-pinned to the true contract.

## Fix

Test-only, `tests/test_whatsapp.py` (`SelfChatLidTests`, +36/−3):

- `test_lid_self_chat_unknown_when_bridge_reports_no_lid`
  (now `:423-457`): same setup, same `/help` probe text, re-pinned
  to the true contract — `incoming` True, `from_owner` True,
  `owner_command` True, `self_chat` **absent**,
  `own_message` absent — plus an explicit
  `assertFalse(adapter._is_self_chat(self.LID, "dm"))` so the
  safe-default half is asserted directly, not inferred. The
  docstring records the re-pin and why (slice 227, command branch,
  truth fix, probe table in this doc).
- New negative control
  `test_lid_self_chat_unknown_no_lid_plain_text_stays_persist_only`
  (`:459-475`): same setup, non-command text `"hi"` — the safe
  default as the original test meant it: `incoming` False,
  `own_message` True, `self_chat` absent, `owner_command` absent.

No production file touched. No limit, cap, or behaviour changed.
No test deleted, no assertion loosened — the re-pinned test
asserts more (7 assertions incl. the `_is_self_chat` check) than
the original (5).

## Before / after

### Target test

| | before | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|
| `test_lid_self_chat_unknown_when_bridge_reports_no_lid` (+ new negative control) | **0 / 1** | **2 / 2** | **2 / 2** | **2 / 2** |

Negative control: the fixed file was copied to scratch, the base
blob restored over the worktree copy via `git show
b6038538:tests/test_whatsapp.py` (no stash), the target re-run —
**fails again with the identical assertion** (`AssertionError:
True is not false`, `test_whatsapp.py:432`). The fixed file was
then restored from the scratch copy; `git diff --stat` back to
exactly the fix (1 file, 36 insertions / 3 deletions). The
re-pin is what flips the test.

### Touched file in full

| File | before | after |
|---|---|---|
| `tests/test_whatsapp.py` (43 → 44 tests, +1 negative control) | 42 / 1 (lid only) | **44 / 0** |

### Social organ tests (49 files, slice-165 definition)

| | slice 226 after (plain) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (no error) | **1035 / 2 / 1 (no error)** | **1035 / 2 / 1 (no error)** |
| failure set | 2 | **identical to slice 226's plain AND isolated after-sets** | **identical to plain after** |

Plain: ~18 min, single attempt. Isolated: ~20 min, single
attempt. The failure-set diff against slice 226's plain and
isolated after-sets is empty (modulo the extractor's header line
carrying the xml path): the two G failures are byte-identical in
both sets, and the isolated after-set is identical to this
slice's plain after-set. Nothing flips in either direction —
expected: this slice touches no production code and no social-set
file other than the one re-pinned test.

Remaining failures in the set (2, no error):

- G ×2 — `cryptography` missing in this cell
  (`test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
  `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`).

### Neighbours — standard 9-file set (250 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | after plain (1st) | after plain (retry) | after isolated |
|---|---|---|---|
| collected | 250 | 250 | 250 |
| passed / failed / skipped | 248 / 1 / 1 | **249 / 0 / 1** | **249 / 0 / 1** |
| skip | `test_9_boomplay_search_live` | same | same |

The first plain run's single failure was
`test_fix17_weaknesses.py::test_8_archiveorg_film_search_live`
(a live network test: archive.org search returned `[]`, no
exception, so no skip). It is in a file this slice does not
touch, and it **passes alone** on this tree and **passes on a
clean sequential retry** (249/0/1) and isolated (249/0/1): it
flaked only while the social isolated run was concurrently
running — a load/network flake, not a regression. Both
re-runs are reported honestly here; the first run is kept as
`runs/neighbours9_after_plain.*` and the retry as
`runs/neighbours9_after_plain_retry.*`.

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply):

| file | base | after |
|---|---|---|
| `tests/test_whatsapp.py` | 10 errors (I001, SIM105 ×4, F841, UP041 ×4) | **10 errors, identical rule sets** — the diff is only line-number shifts from the added lines |

No new ruff finding from this slice (same 10→10 as slice 226).

## Clock ratchet

No clock reads added or removed — the fix re-pins a test, not
clocks — so `tests/test_no_direct_clock.py` needs no re-pin and
was not re-pinned. Its state is exactly its base state: 1 failed,
1 passed, failing only on the pre-existing drift —
`tests/test_games_economy_branch.py: 11 direct clock reads,
above baseline 9` — slice 212's note, out of scope for this
slice. (Verified after the fix: same single failure.)

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s227/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s227/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s227/tmp`.

- Exit code: **0**, single attempt, ~313 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks);
  `NoMorals Core 0.1.0 profile=workstation`, database at the
  fresh home (`schema v0`, latest v96, 96 pending, read-only,
  0 tables, integrity ok), `disk: 52.9GB free`.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–226. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s227/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work and after all plain runs. The plain
pytest runs leaked 6 test files into the real home — the failure
telemetry `~/.nomorals/failures/museum.json` and five generated
voice intros `~/.nomorals/social/voice_intros/prof_*.wav` (same
shape as slices 218–226). Per the slice-57 lesson, all 6 were
moved (not deleted) to
`~/workspace/cap-sweep-scratch/s227/realhome_leaked/`. Final diff
vs the before snapshot: nothing — the real home is exactly as it
was.

## Census

Regen was required: the fix adds a net +32 non-blank,
non-comment lines and +1 test function, so
`tests/test_stale_numbers.py` failed at the first after-check on
`test_test_and_line_counts_in_docs` (expected `53,324`,
docs still said `53,323`). Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py`:
total lines 2,263,776 → **2,263,808** (+32), test
functions 53,323 → **53,324** (+1), test files 2,561, total
files 5,868, `nomorals/` lines 1,472,361, `nomorals/`
files 3,280 — all unchanged. README.md updated in 3
spots and `docs/SUITE_RUNTIME.md` updated (branch
`feat/games-classes-improve-slice227`, same date
2026-12-20) in the same commit; no `.py` file was added
or removed between the final regen and the commit.
`tests/test_stale_numbers.py` **7/7** after regen (it was
7/7 at base too).

## Leftovers

The lid pin is now closed. The remaining failures found by this
slice's runs, all independent of this slice and none fixed here:

- G ×2 in the social set — `cryptography` missing in
  this cell (see the social table above). No install.
- `tests/test_adapters_pass41.py` ×3, all failing alone
  on pristine base (slice 226's note, re-recorded, not
  re-verified here): `TestWhatsAppFlushRendering::test_flush_converts_telegram_html_to_whatsapp`
  and `::test_flush_splits_long_text`, and
  `TestWhatsAppHelpMenuWiring::test_whatsapp_help_gets_whatsapp_menu`.
  Later slices own them.
- Slice 212's ratchet-drift note, unchanged:
  `tests/test_no_direct_clock.py` fails at base on
  `tests/test_games_economy_branch.py` (11 direct clock
  reads vs baseline 9) — a later slice owns that drift.
- Slice 213's gapfix192 `/game` failover note:
  `tests/test_gapfix192_double_reply.py::test_bot_present_game_no_room_one_reply_bot_only`
  — fails alone at base (answers with a `read go …` document
  instead of the game list).
- Neighbours flake (not a leftover failure — it passes on
  retry): `test_fix17_weaknesses.py::test_8_archiveorg_film_search_live`
  is a live network test that returns `[]` instead of skipping
  when archive.org answers empty under concurrent load.

## Files changed

- `tests/test_whatsapp.py` — `SelfChatLidTests`: the no-lid
  pin re-pinned to the true contract (command delivers as
  `owner_command`, never `self_chat`) + new negative-control
  test pinning persist-only for non-command text
  (36 insertions / 3 deletions).
- `README.md` — census re-pin, 3 spots (2,263,808 lines;
  53,324 test functions; branch slice227).
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers;
  branch slice227).
- `docs/CAPS_SWEEP_SLICE227.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s227/` —
  `failset.py` (junitxml extractor),
  `social_files.txt` (organ file list), `run_social.sh` /
  `run_n9.sh` (repeat runners), `runs/` (target before +
  after ×3 + negctrl + whatsapp before/after + probe +
  stale before/after/regn + ratchet after + social plain +
  isolated + neighbours plain + plain retry + iso +
  archiveorg alone `.txt/.xml`,
  `social_after_plain_failset.txt` /
  `social_after_iso_failset.txt`), `ruff/` (base blob +
  base/after outputs), `doctor.log` (exit 0, 14 ✓ / 8 ✗),
  `iso_home_after_iso/` + `iso_nmhome_after_iso/` +
  `iso_home_n9_after_iso/` + `iso_nmhome_n9_after_iso/`
  (isolated pytest homes), `nm_home_doctor/` +
  `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the 6 moved files),
  `regen_after.txt` (census regen output),
  `negctrl_fixed_test_whatsapp.py` (fixed-file copy for the
  negative-control restore), `probe.py` (mechanism probe),
  `tmp/` (pytest TMPDIR).
