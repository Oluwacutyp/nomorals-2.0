# Caps sweep — slice 228: fix the three test_adapters_pass41 failures at cause

## What this slice did

Closes slice 226's leftover: the 3 failing tests in
`tests/test_adapters_pass41.py` (19/3 on base, each failing
alone). Two are one shared root cause — a stale test rig stub
whose signature no longer matches the production seam it
stubs — and the third is a stale pin: the WhatsApp /help test
pins the text-form fallback menu in a context production
deliberately routes to the live menu session. No production
code is touched. The file is now 23/0 (22 + 1 new negative
control that pins the fallback the old /help pin meant to
pin).

Worktree `~/workspace/nomorals-2.0-gc-s228`, base `65b41bfc`
(slice 227 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s228/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The defects (verified on pristine base before fixing)

Full file on pristine base: **19 passed / 3 failed**. Each
failing test also fails alone on base (all three re-run alone,
exit 1, identical assertions).

### 1–2. The flush tests — stale rig stub, not a production bug

`TestWhatsAppFlushRendering::test_flush_converts_telegram_html_to_whatsapp`
(`:86`) and `::test_flush_splits_long_text` (`:102`) both
fail at the same line, the same way:

```
ok = adapter._deliver_entry({...})
assert ok is True
E   assert False is True
```

The mechanism, read from the code and proven by probe
(`~/workspace/cap-sweep-scratch/s228/probe_flush.py`,
worktree `nomorals.__file__` asserted):

- `_deliver_entry` (`nomorals/social/chat/whatsapp.py:1896`)
  renders text entries exactly like the live path, then
  sends each chunk through `_send_text_outcome` (`:1971-1974`)
  — with `mentions=entry_mentions if i == 0 else None`.
- The production seam `_send_text_outcome` (`:2893-2897`)
  takes `mentions` (`*, reply_to="", buttons=None,
  mentions=None, fresh=False`); both production call sites
  (`_deliver_entry` and `_send_with_retry` `:3056`) pass it.
- The test's recorder stub (`test_adapters_pass41.py:77`)
  does NOT take `mentions`:

  ```python
  def _record(chat, text, *, reply_to="", buttons=None, fresh=False):
  ```

  so the call raises `TypeError: _record() got an
  unexpected keyword argument 'mentions'`, which
  `_deliver_entry`'s outer `except Exception` swallows
  (`:1983-1985`) and returns `False` — nothing is ever
  sent, `sent == []`.

Probed on base, old stub vs a stub that accepts `mentions`:

| | old stub | stub + `mentions=None` |
|---|---|---|
| `_deliver_entry` returns | **False**, `sent == []` | **True** |
| converted text sent | — | `*hello* *bold* ```code```` |
| long text (~81k) | False | **True**, 2 chunks, max 65,534 ≤ 65,536 |

The probe also confirms `_send_rendered_image` returns
`None` for both texts, so the `_send_text_outcome` path
is the one reached — and the conversion + splitting the
tests pin work exactly as designed once the stub matches
the seam. History cannot arbitrate (the `mentions=`
call and the test file both arrive in the squashed
`e6a9545e`), so the call rests on the surrounding code:
the sibling rig in `tests/test_social_adapters_deep.py:360`
stubs the same seam WITH `mentions=None` in its signature
and passes — this file's stub is the only one that
doesn't match. **Diagnosis (b): stale rig.** The fix is
test-side: add `mentions=None` to the stub. No production
change, no assertion loosened — both tests still assert
the full conversion (`<b>`/`**` gone, `*hello*`/`*bold*`
present) and the split (≥2 chunks, each ≤ 65,536).

Slice 226's change to this file is NOT the cause: slice
226 only changed `_wa_connected` (the live-bridge rig),
while these tests use `_adapter_with_recorder`, a
different helper slice 226 never touched — and the
`mentions` mismatch predates slice 226 (it arrives in
`e6a9545e`). The slice-226 isolation is kept as-is.

### 3. The WhatsApp /help test — stale pin, not a production bug

`TestWhatsAppHelpMenuWiring::test_whatsapp_help_gets_whatsapp_menu`
(`:568`):

```
out = runtime.handle_control("/help", key, message=self._msg("/help", key))
assert "the text form of the menu" in out
E   AssertionError: assert 'the text form of the menu' in
    ActionableMessage(text='╭━━〔 ✨ ᴅᴇᴠᴏɴ — ᴄᴏᴍᴍᴀɴᴅ ᴍᴇɴᴜ 〕━━┈⊷\n┃ ✫ 👋 ', buttons=[[('💬 groups', 'list groups'), ...]])
```

The mechanism, read from the code and proven by probe
(`~/workspace/cap-sweep-scratch/s228/probe_help.py`,
`probe_help2.py`, worktree `nomorals.__file__` asserted):

- `help_menu("whatsapp")` IS `whatsapp_menu()` and DOES
  contain both pinned markers (`"the text form of the
  menu"` at `control.py:2556`, small-capped
  `"ɢʀᴏᴜᴘs & ᴄᴏᴍᴍᴜɴɪᴛɪᴇs"`). The menu the test pins
  exists and is correct — it is just not what this call
  returns.
- The runtime's `kind == "help"` branch
  (`nomorals/agents/partner/runtime.py:13405`) DOES call
  `help_menu("whatsapp")` for bare /help on WhatsApp —
  but only AFTER `_menu_session_reply` (`:10975`), which
  returns first whenever the surface can hold the live
  menu. Its docstring documents the deliberate design:
  "WhatsApp takes the session render too since the
  buttons completion (2026-11-08): its catalog was
  authored per-platform all along (menu_session_render
  renders the whatsapp section tree)… the text-only
  whatsapp_menu() frame remains the fallback for
  buttonless contexts below. Buttonless surfaces and
  internal (message=None) calls keep the text path."
- The test passes a real inbound message on a
  buttons+edit surface, so it gets the session home
  (1,374 chars, `ActionableMessage` with tappable
  category buttons), not the 63,431-char text frame.
  The session home is WhatsApp-authored — probed
  `menu_session_render(platform="whatsapp") !=
  menu_session_render(platform="telegram-bot")` — and
  renders the groups row in script (`𝓰𝓻𝓸𝓾𝓹𝓼 &
  𝓬𝓸𝓶𝓶𝓾𝓷𝓲𝓽𝓲𝓮𝓼 — ❶⓿❽ commands`) with a `👥 groups
  & communities` button, never the fallback's
  small-caps row or its "text form" line.
- The fallback is alive, not dead code — probed:
  `handle_control("/help", whatsapp_key, message=None)`
  returns a `str` that IS exactly `whatsapp_menu()`
  (equality holds), containing both old markers.

So the test pins the fallback frame in the one context
where production deliberately serves the session home.
The evidence for production being right:

1. **The session-first order is deliberate and dated
   in the code** (2026-11-08 buttons completion,
   2026-11-07 paging law), and the sibling suites pin
   `menu_session_render` as the live menu across
   platforms (`tests/test_bot_menu_session.py`,
   `tests/test_menugrid_pass.py`,
   `tests/test_all_surfaces_buttons_entity.py`).
2. **The fallback is still served where the design
   says it is** — the message=None probe returns
   `whatsapp_menu()` exactly. The "WhatsApp gets its
   OWN menu" rule is not dead code; it just has two
   forms, and the test pinned the wrong form for its
   context.
3. **The test's own history points the same way.**
   Its comment already records a 2026-11-11 re-pin
   acknowledging "F1 made buttons real" — the test was
   written for the buttons-real era but kept pinning
   the pre-buttons text form in a buttons context.
4. **The class's sibling passes by pinning what the
   runtime actually serves**: `test_telegram_help_unchanged`
   asserts `"the full catalog"` because bare /help on
   the bare `telegram` key falls through to
   `detailed_help()` — the class pins the per-platform
   truth, not a dictated render.

**Diagnosis (b): stale pin.** Production is not changed;
the test is re-pinned to the true contract (see Fix).

## Fix

Test-only, `tests/test_adapters_pass41.py` (44 insertions /
13 deletions):

- **Flush stub** (`:77-78`): `_record` gains
  `mentions=None`, matching the `_send_text_outcome`
  seam signature (and the sibling rig in
  `test_social_adapters_deep.py:360`). No other change
  to either flush test.
- **Help test** (`test_whatsapp_help_gets_whatsapp_menu`,
  now `:562-595`): re-pinned to the live session home
  at the same strength — asserts the fallback line is
  NOT in the served text, the session header
  (`"ᴅᴇᴠᴏɴ — ᴄᴏᴍᴍᴀɴᴅ ᴍᴇɴᴜ"`), the paging line
  (`"tap a category — every page lives in this one
  message"`), the script groups row
  (`"𝓰𝓻𝓸𝓾𝓹𝓼 & 𝓬𝓸𝓶𝓶𝓾𝓷𝓲𝓽𝓲𝓮𝓼"`), and the
  tappable `('👥 groups & communities', 'list groups')`
  button. The glyph strings were derived from the live
  render by `~/workspace/cap-sweep-scratch/s228/apply_help_repin.py`
  (which reads `menu_session_render(platform="whatsapp")`
  and extracts the exact lines, with codepoint
  spot-checks), never typed from memory — the same
  discipline as slice 222. The class docstring is
  corrected to the true contract (session home on
  buttons surfaces, `whatsapp_menu()` frame as the
  buttonless fallback).
- **New negative control**
  `test_whatsapp_help_buttonless_gets_text_form_menu`
  (`:597-611`): the same setup with `message=None` —
  asserts the reply IS a `str` equal to
  `whatsapp_menu()`, containing `"the text form of the
  menu"` and `"ɢʀᴏᴜᴘs & ᴄᴏᴍᴍᴜɴɪᴛɪᴇs"`. This pins
  the fallback the original test meant to pin, in the
  context where the design actually serves it.

No production file touched. No limit, cap, or behaviour
changed. No test deleted, no assertion loosened — the
re-pinned help test asserts more (6 assertions incl. the
button check) than the original (3).

## Before / after

### Target tests (alone)

| | before (alone) | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|
| `test_flush_converts_telegram_html_to_whatsapp` | **0 / 1** (`assert ok is True`, `:86`) | **1 / 1** | **1 / 1** | **1 / 1** |
| `test_flush_splits_long_text` | **0 / 1** (`assert ok is True`, `:102`) | **1 / 1** | **1 / 1** | **1 / 1** |
| `test_whatsapp_help_gets_whatsapp_menu` | **0 / 1** (`'the text form of the menu' in ActionableMessage…`, `:568`) | **1 / 1** | **1 / 1** | **1 / 1** |
| new negative control `test_whatsapp_help_buttonless_gets_text_form_menu` | — (did not exist) | **1 / 1** | **1 / 1** | **1 / 1** |

Negative control: the fixed file was copied to scratch,
the base blob restored over the worktree copy via
`git show 65b41bfc:tests/test_adapters_pass41.py` (no
stash), the 3 original targets re-run — **all 3 fail
again with the identical assertions** (flush `:86`/`:102`
`assert False is True`; help `:568` the same
`'the text form of the menu' in ActionableMessage…`).
The fixed file was then restored from the scratch copy;
`git diff --stat` back to exactly the fix (1 file, 44
insertions / 13 deletions). The fix is what flips the
tests.

### Touched file in full

| File | before | after |
|---|---|---|
| `tests/test_adapters_pass41.py` (22 → 23 tests, +1 negative control) | 19 / 3 | **23 / 0** |

### Social organ tests (49 files, slice-165 definition)

| | slice 227 after (plain) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (no error) | **1035 / 2 / 1 (no error)** | **1035 / 2 / 1 (no error)** |
| failure set | 2 | **identical to slice 227's plain AND isolated after-sets** | **identical to plain after** |

Plain: ~17 min, single attempt. Isolated: ~19 min, single
attempt. No run was killed by a restart. The failure-set
diff against slice 227's plain and isolated after-sets is
empty (modulo the extractor's header line carrying the xml
path): the two G failures are byte-identical in both sets,
and the isolated after-set is identical to this slice's
plain after-set. Nothing flips in either direction —
expected: this slice touches no production code and no
social-set file other than the one re-pinned test (which
is not in the organ set).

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

| | after plain | after isolated |
|---|---|---|
| collected | 250 | 250 |
| passed / failed / skipped | **249 / 0 / 1** | **249 / 0 / 1 — identical** |
| skip | `test_9_boomplay_search_live` | same |

Both runs clean on the first attempt — no live-test flake
this slice (slice 227's `test_8_archiveorg_film_search_live`
flake did not recur).

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply):

| file | base | after |
|---|---|---|
| `tests/test_adapters_pass41.py` | 5 errors (F401 ×2, SIM105, F841, SIM115) | **5 errors, identical rule sets** — the diff is only line-number shifts from the added lines |

No new ruff finding from this slice (same 5→5 as slice 226).

## Clock ratchet

No clock reads added or removed — the fix matches a stub
signature and re-pins a menu test, not clocks — so
`tests/test_no_direct_clock.py` needs no re-pin and was
not re-pinned. Its state is exactly its base state: 1
failed, 1 passed, failing only on the pre-existing drift
— `tests/test_games_economy_branch.py: 11 direct clock
reads, above baseline 9` — slice 212's note, out of
scope for this slice. (Verified after the fix: same
single failure, byte-identical message.)

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s228/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s228/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s228/tmp`.

- Exit code: **0**, single attempt, ~233 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks);
  `NoMorals Core 0.1.0 profile=workstation`, database at the
  fresh home (`schema v0`, latest v96, 96 pending, read-only,
  0 tables, integrity ok), `disk: 52.5GB free`.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–227. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s228/doctor.log`.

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
shape as slices 218–227). Per the slice-57 lesson, all 6 were
moved (not deleted) to
`~/workspace/cap-sweep-scratch/s228/realhome_leaked/`. Final diff
vs the before snapshot: nothing — the real home is exactly as it
was.

## Census

Regen was required: the fix adds a net +17 non-blank,
non-comment lines and +1 test function, so
`tests/test_stale_numbers.py` failed at the first after-check on
`test_test_and_line_counts_in_docs` (expected `53,325`,
docs still said `53,324`). Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py`:
total lines 2,263,808 → **2,263,825** (+17), test
functions 53,324 → **53,325** (+1), test files 2,561, total
files 5,868, `nomorals/` lines 1,472,361, `nomorals/`
files 3,280 — all unchanged. README.md updated in 3
spots and `docs/SUITE_RUNTIME.md` updated (branch
`feat/games-classes-improve-slice228`, same date
2026-12-20) in the same commit; no `.py` file was added
or removed between the final regen and the commit.
`tests/test_stale_numbers.py` **7/7** after regen.

## Leftovers

The three `test_adapters_pass41.py` failures are now
closed. The remaining failures found by this slice's
runs, all independent of this slice and none fixed here:

- G ×2 in the social set — `cryptography` missing in
  this cell (see the social table above). No install.
- Slice 212's ratchet-drift note, unchanged:
  `tests/test_no_direct_clock.py` fails at base on
  `tests/test_games_economy_branch.py` (11 direct clock
  reads vs baseline 9) — a later slice owns that drift.
- Slice 213's gapfix192 `/game` failover note:
  `tests/test_gapfix192_double_reply.py::test_bot_present_game_no_room_one_reply_bot_only`
  — fails alone at base (answers with a `read go …` document
  instead of the game list).

## Files changed

- `tests/test_adapters_pass41.py` — flush recorder stub
  gains `mentions=None` (matches the
  `_send_text_outcome` seam); WhatsApp /help test
  re-pinned to the live menu session home; new
  buttonless-fallback negative control; class docstring
  corrected (44 insertions / 13 deletions).
- `README.md` — census re-pin, 3 spots (2,263,825 lines;
  53,325 test functions; branch slice228).
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers;
  branch slice228).
- `docs/CAPS_SWEEP_SLICE228.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s228/` —
  `failset.py` (junitxml extractor),
  `social_files.txt` (organ file list), `run_social.sh` /
  `run_n9.sh` (repeat runners), `runs/` (adapters before/after
  + targets alone ×3 + negctrl + stale before-regen /
  after-regen + ratchet after + social plain + isolated +
  neighbours plain + isolated `.txt/.xml`,
  `*_failset.txt` files), `ruff/` (base blob + base/after
  outputs), `doctor.log` (exit 0, 14 ✓ / 8 ✗),
  `iso_home_after_iso/` + `iso_nmhome_after_iso/` +
  `iso_home_n9_after_iso/` + `iso_nmhome_n9_after_iso/`
  (isolated pytest homes), `nm_home_doctor/` + `doctor_home/`
  (isolated doctor homes), `realhome_before.txt` /
  `realhome_after.txt` / `realhome_final.txt` (real-home
  snapshots) + `realhome_leaked/` (the 6 moved files),
  `regen_after.txt` (census regen output),
  `negctrl_fixed_test_adapters_pass41.py` (fixed-file copy for
  the negative-control restore), `probe_flush.py` /
  `probe_help.py` / `probe_help2.py` (mechanism probes),
  `apply_help_repin.py` (the codepoint-derived re-pin edit),
  `tmp/` (pytest TMPDIR).
