# Caps sweep — slice 241: fix the 4 test_tools_sweep registry-drift failures (4/4)

## What this slice did

Closes the remaining 4 failures from slice 198's note ("13 test_captcha
service-path/SSRF + 4 test_tools_sweep registry-drift = 17") — slice 240
closed the captcha 13, these 4 are the rest of the 17. Triage on pristine
base proves the 4 split into TWO clusters with TWO different root causes,
both test-side, both predating the CR-7 / tools-cmdline production changes
that drifted the pins:

- **Cluster A (×3): the CR-7 capability gate.** `ToolRegistry.register`
  in strict mode (the default) now raises `ValidationError` on an empty
  capability (`registry.py:3197`, CR-7). The three tests were written
  before CR-7 and register tools with no capability at all, so they die
  at registration — before the behaviour they actually pin (close-name
  suggestion, idempotency replay, prompt-listing rendering) is ever
  reached. The guard is correct and untouched; the fix declares a
  capability at each registration, using the repo's established shapes:
  the real capability where one exists (`fs.read` for `fs_read`), the
  sanctioned public shape (`capability="none"` +
  `annotations={"read_only": True}`) for the two dummy lambdas, which
  touch nothing real and for which no mail capability exists in
  `Capability.ALL`.
- **Cluster B (×1): a stale `_type_name` pin.** The test pinned
  `_type_name("list[str]") == "list[str]"` (passthrough), but production
  deliberately collapses generic/union hints to their base JSON Schema
  type (`list[str]` -> `array`, `dict[str, Any]` -> `object`,
  `Optional[str]` / `str | None` -> `string`) since the Dec 12
  tools-cmdline follow-up (merge `19ea1475`, "tools_list/help exist,
  schema any 1636->96, uncaps"), which postdates the test file's last
  change. The pin is stale against live production behaviour; the fix
  updates the pin to `"array"` and pins the other three documented
  collapses too. The only production line touched is the stale comment
  above `_TYPE_ALIASES`, which still claimed `list[str]` passes through
  unchanged — corrected to describe the collapsing behaviour. No
  production behaviour changed anywhere.

No guard, cap, or policy line was weakened; no production knob was added;
no test was deleted; no assertion was weakened (the one changed assertion
tracks a deliberate, documented production behaviour, and three new
assertions pin it further). The file is now fully green (46/46).

Worktree `~/workspace/nomorals-2.0-gc-s241`, base `0d6f3978` (slice 240
head), venv `~/.venv-s10` (verified `nomorals.__file__` is the worktree
copy on every probe and pytest run). `TMPDIR=~/workspace/cap-sweep-scratch/s241/tmp`.
All probes ran with isolated `HOME`/`NM_HOME`; plain runs used the real
home (leaks moved, not deleted — see Real-home note), isolated runs used
scratch `HOME`/`NM_HOME`.

## Triage — the 4 on pristine base

Full file on pristine base (`runs/tools_before.txt` / `.xml`):
**46 collected, 42 passed / 4 failed / 0 skipped, 0 errors** — the
recorded 4, failset identical to slice 198's note. Every one reproduced
alone first (4 separate pytest processes, `runs/alone_a1..a4.*`, all
exit 1 with the same symptom as the full run).

| # | Test | Exact error (base, alone) | Cluster / root cause |
|---|---|---|---|
| 1 | `RegistrySweepTests::test_close_name_suggestion` | `ValidationError: tool 'send_email': empty capability — declare a real capability, or capability='none' with read_only=True for a genuinely public tool` (`registry.py:3197`, at `reg.register`) | A — CR-7 strict gate; test predates it, declares no capability |
| 2 | `RegistrySweepTests::test_idempotency_key_replays_result` | `ValidationError: tool 'flip': empty capability — …` (same site) | A — same |
| 3 | `RegistrySweepTests::test_listing_renders_param_names_not_schema_keys` | `ValidationError: tool 'fs_read': empty capability — …` (same site) | A — same |
| 4 | `RegistrySweepTests::test_type_name_maps_python_to_json_schema` | `AssertionError: 'array' != 'list[str]'` (`test_tools_sweep.py:137`) | B — stale pin; production collapses generics deliberately since merge `19ea1475` (Dec 12) |

**Classification: rig gap (stale pins against drifted production), not a
production bug, not a guard defect, not an env gap.** Nothing in the
file is an env gap (no missing package is involved), and no other test
in the file fails — the remaining 42 pass, including the neighbouring
registry tests (`test_annotations_defaults_per_kind`,
`test_schema_is_exact`, `test_wrapped_schema_parameters_normalize_to_flat`,
`test_format_params_variants`) which exercise the same registry paths
without registering capability-less tools.

### Why the fix is test-side, not production-side

- Cluster A: the CR-7 gate is a deliberate, documented guard (comment
  at `registry.py:3186-3187`, modes documented at `registry.py:2969-2974`:
  strict default, public, legacy). Registering a tool with no capability
  is exactly what it is meant to reject. The tests never meant to pin
  the capability gate — they pin suggestion / idempotency / listing —
  so the fix supplies what the gate asks for, in the shapes the repo
  already uses for dummy tools (`test_audit_fix_registry.py:114`,
  `test_control_plane.py:36,45`, `test_d18p6_registry_fields.py:47-61`:
  `capability="none", annotations={"read_only": True}`) and the real
  capability where one exists (`test_batchb_registry_identity.py:317`:
  `capability="fs.read"`). Using `capability_mode="legacy"` on the test
  registries would have sidestepped the guard instead of satisfying it
  and was not used. No mail capability exists anywhere in
  `Capability.ALL` or in any production registration (grep for `send_email`
  / mail capabilities: no hits), so `send_email` takes the dummy-tool
  shape rather than an invented capability string — an invented string
  would land in `_discovered_extensions`, not in `Capability.ALL`.
- Cluster B: `_type_name`'s own inline comment documents the collapse
  (`registry.py`, "list[str] -> array, dict[str, Any] -> object,
  str | None -> string, Optional[str] -> string: JSON Schema has no
  generics/unions here"), and the stripping code arrived in merge
  `19ea1475` (2026-12-12), after the test file's last change
  (2026-12-08). The only other `list[str]` type strings in the repo
  (`nomorals/security/seed_sources.py:320`, a `parameters` dict, and
  `tests/test_tools_cmdline_parity.py:223`, a parameters pin) flow through
  the same `_type_name` mapping at schema build time (`registry.py:201`)
  and pin nothing about passthrough, so nothing else depends on the old
  pin. Reverting production to passthrough would break the documented
  JSON-Schema mapping the cmdline follow-up deliberately shipped.

### Probe verdicts (pristine base, `probe_fix_shape.py`, 6/6)

| Step | Verdict |
|---|---|
| `send_email` registered `capability="none"` + `read_only`, `call("send_emial")` | `ok: False`, error `unknown tool 'send_emial'. Did you mean: send_email? …` — the close-name path works once registration succeeds; `call()` returns `ToolNotFound` before any capability check |
| `flip` same shape, `k1` ×2 then `k2` | call counts 1 then 2 — idempotency replay intact |
| `fs_read` with `capability="fs.read"`, `prompt_listing()` | line `- fs_read(path, encoding='utf-8', max_bytes=100): read a file`; no `type, properties, required`, no `additionalProperties` |
| `_type_name("list[str]")` | `"array"` (live production behaviour) |
| `_type_name("dict[str, Any]")` / `("Optional[str]")` / `("str | None")` | `"object"` / `"string"` / `"string"` — the documented collapses |
| `_type_name("str")` | `"string"` — simple names unchanged |

## Fix

Test-side, `tests/test_tools_sweep.py` (26 insertions / 4 deletions in the
test file), plus a 5-line comment correction in `nomorals/tools/registry.py`
(5 insertions / 3 deletions, comment only, no behaviour). No production
line of code changed. No limit, cap, or behaviour changed. No test
deleted.

- `test_close_name_suggestion`: `reg.register("send_email", …)` gains
  `capability="none", annotations={"read_only": True}` + a comment
  naming CR-7 and the absence of a mail capability.
- `test_idempotency_key_replays_result`: `reg.register("flip", …)` gains
  the same declaration + comment.
- `test_listing_renders_param_names_not_schema_keys`:
  `reg.register("fs_read", …)` gains `capability="fs.read"`.
- `test_type_name_maps_python_to_json_schema`: the stale
  `_type_name("list[str]") == "list[str]"` pin becomes `"array"`, with
  three new pins for the other documented collapses
  (`dict[str, Any]` -> `"object"`, `Optional[str]` -> `"string"`,
  `"str | None"` -> `"string"`) and a comment citing merge `19ea1475`.
- `nomorals/tools/registry.py`: the stale header comment above
  `_TYPE_ALIASES` ("maps only these exact simple names; anything else
  (`list[str]`, `str | None`, `Optional[str]`, …) passes through
  unchanged") now describes the collapse — the inline comment inside
  `_type_name` already did, so the two comments now agree.

Not done: no `capability_mode="legacy"` anywhere, no
`allow_private_ips`-style bypass, no production knob, no change to the
CR-7 gate (`registry.py:3186-3203` untouched), no change to `_type_name`
itself.

## Before / after

### Target tests (alone)

| | before (alone, 4 separate processes) | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|
| all 4 targets | **0 / 4** (each exit 1, same symptom as the full run) | **4 / 4** | **4 / 4** | **4 / 4** |

(Three after-runs, all 4/4, isolated `HOME`/`NM_HOME`.)

Negative control: the fixed test file was copied to scratch, the base
blob restored over the worktree copy via
`git show 0d6f3978:tests/test_tools_sweep.py` (no stash), the 4 targets
re-run — **all 4 fail again with the identical failset and identical
failure text** (`runs/targets_negctrl.xml`: 4 failures, same 4 names;
failure-text diff vs `runs/tools_before.txt` empty). The fixed file was
then restored from the scratch copy; `git diff --stat` back to exactly
the fix (2 files, 27 insertions / 7 deletions). The declarations + the
corrected pin are what flip the tests. (The registry.py base blob was
also restored for the commerce-before run and then restored to the fix;
its diff is comment-only, so it cannot flip any test.)

### Touched file in full

| File | before | after |
|---|---|---|
| `tests/test_tools_sweep.py` (46 tests, none added/removed) | 42 / 4 / 0 | **46 / 0 / 0** |

The file is now fully green. The failset diff against before is exactly
the 4 fixed tests; no other flip.

### Commerce organ tests (13 files + guard, slice 194/195 list)

| | before (plain, base blobs) | after (plain) |
|---|---|---|
| collected | 298 | **298** |
| passed / failed / skipped | 293 / 5 / 0 (+0 errors) | **293 / 5 / 0 (+0 errors)** |
| failure-set diff | — | **empty** |

The after run reproduces the before set exactly (298:293/5/0, failset
identical to slice 240's after-set). The 5 remaining failures are the
triage leftovers, unchanged: camel ×1, matplotlib ×1, pass91 ×3 (pandas
×2, health-loop ×1 — all env gaps, no installs). Before run ~5m03s,
after run ~4m40s, single attempt each, both completed cleanly.

### Social organ tests (49 files, slice-165 definition)

| | slice 240 after (plain / isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (+0 errors) | **1035 / 2 / 1 (+0 errors)** | **1035 / 2 / 1 (+0 errors)** |
| failure set | G ×2 (`cryptography` missing) | **identical to slice 240's after set** (diff empty apart from the failset header path) | **identical to plain after** and to slice 240's isolated after set |

No test flips in either direction — expected: this slice touches no
production behaviour and no social-set file. Plain run: ~16m51s
(1010.573 s), single attempt, completed cleanly. Isolated run: first
attempt killed by a runtime restart at ~2m18s (partial output, 53
bytes, no junitxml — discarded, never presented as a result); re-run
from scratch once, ~20m30s (1230.492 s), single attempt, completed
cleanly.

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
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable) | same |

Plain ~3m19s, isolated ~3m22s, single attempt each, both completed
cleanly. No live-test flake on either run this slice.

## Ruff on the touched files

Base blob vs after (ruff run from inside the worktree,
`~/.venv-s10/bin/ruff`; after read via `--stdin-filename` so the
test-file import rules apply):

| file | base | after |
|---|---|---|
| `tests/test_tools_sweep.py` | 9 pre-existing (I001 ×7, F401 ×1, B017 ×1) | **same 9, identical rule codes** (line numbers shift past the added lines; nothing new) |
| `nomorals/tools/registry.py` | (baseline) | **identical findings** (diff empty) |

No new ruff finding from this slice. The pre-existing findings
(unsorted import blocks, the unused `SolveBudget` import in
`test_report_solve_methods`, the blind-`Exception` assert in the osint
test) are untouched — style debt, not this slice.

## Clock ratchet

No clock reads added or removed — the fix declares capabilities, updates
one pin, and corrects a comment; no `time.time()` / `datetime.now()`
calls anywhere in the diff — so `tests/test_no_direct_clock.py` needs
no re-pin and was not re-pinned. Its state: **2/2 at base and after**.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`.../s241/nm_home_doctor`, absolute paths; `HOME` also isolated to
`.../s241/doctor_home`), run from inside the worktree with `PYTHONPATH`
pointed at the worktree and `TMPDIR=.../s241/tmp`.

- Exit code: **0**, single attempt, ~3m59s (239.758 s), captured
  directly from the foreground run.
- Output: health report, no tracebacks or errors.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices 109–123
  and slices 160–240. The 8 ✗ are all "not provisioned/installed on
  this machine yet — provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s241/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside the
worktree with a `nomorals.__file__` guard asserting the worktree copy.
No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work (8,703 files) and after all plain runs.
The plain pytest runs leaked 7 test files into the real home — the
usual failure telemetry `~/.nomorals/failures/museum.json` and
`~/.nomorals/failures/tools.proxylab.json`, plus five generated voice
intros `~/.nomorals/social/voice_intros/prof_*.wav`. Per the slice-57
lesson, all 7 were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s241/realhome_leaked/`. Final file-list
diff vs the before snapshot: nothing — the real home is exactly as it
was by file list.

## Census

Regen was required: the fix adds net lines, so
`tests/test_stale_numbers.py` failed at the first after-check on
`test_test_and_line_counts_in_docs` (expected `2,264,128 non-blank`,
live count `2,264,135`). Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py`:
total lines 2,264,128 → **2,264,135** (+7), test functions 53,335,
test files 2,561, total files 5,868, `nomorals/` lines 1,472,367,
`nomorals/` files 3,280 — all unchanged. README.md updated in 3 spots
and `docs/SUITE_RUNTIME.md` updated (branch
`feat/games-classes-improve-slice241`, same date 2026-12-21) in the
same commit; no `.py` file was added or removed between the final
regen and the commit.
`tests/test_stale_numbers.py` **7/7** after regen (it was 7/7 at base
too, and failed 6/7 before the regen).
`tests/test_no_direct_clock.py` **2/2** at base and after.

## Leftovers

- The remaining commerce-organ failures, unchanged by this slice
  (**5 failures, 0 errors**): camel ×1, matplotlib ×1, pass91 ×3
  (pandas ×2, health-loop ×1 — all env gaps, no installs).
- The remaining social-organ failures, unchanged by this slice:
  **2 failures, 0 errors** — G ×2, `cryptography` missing in this cell.
  (No installs — do not install `cryptography`.)
- The picklist floor's ambiguous shapes and the 51 pre-existing
  picklist-file failures recorded by slice 239 remain left for a later
  slice's triage.
- Slice 198's note is now fully closed: 13 captcha + 4 tools-sweep = 17/17.

## Files changed

- `tests/test_tools_sweep.py` — capability declarations on the 3
  CR-7-blocked registrations + the corrected `_type_name("list[str]")`
  pin with 3 new collapse pins (26 insertions / 4 deletions).
- `nomorals/tools/registry.py` — stale `_TYPE_ALIASES` header comment
  corrected to describe generic/union collapsing (5 insertions /
  3 deletions, comment only).
- `README.md` — census re-pin, 3 spots (if regen ran).
- `docs/SUITE_RUNTIME.md` — census re-pin (if regen ran).
- `docs/CAPS_SWEEP_SLICE241.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s241/` —
  `failset.py` (junitxml extractor), `run_commerce.sh` /
  `run_social.sh` / `run_n9.sh` (repeat runners), `runs/`
  (tools before/after + targets before-alone ×4 + targets after ×3 +
  negctrl + stale/ratchet base/after + commerce before/after + social
  plain + isolated + neighbours plain + isolated `.txt/.xml`,
  `*_failset.txt` files), `ruff/` (base blob + base/after outputs),
  `doctor.log`, `iso_home_probe/` + `iso_nmhome_probe/` (probe homes) +
  `iso_home_alone_a*/` + `iso_nmhome_alone_a*/` (alone-run homes) +
  `iso_home_tgt_*/` + `iso_nmhome_tgt_*/` (target after-run homes) +
  `iso_home_social_after*/` etc. (organ isolated homes),
  `nm_home_doctor/` + `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` / `realhome_final.txt`
  (real-home snapshots) + `realhome_leaked/` (the moved files),
  `negctrl_base_test_tools_sweep.py` /
  `negctrl_fixed_test_tools_sweep.py` /
  `negctrl_fixed_registry.py` (negative-control sources),
  `probe_fix_shape.py` / `probe_fix_shape.txt` (fix-shape probe),
  `regen_after.txt` (live census numbers), `tmp/` (pytest TMPDIR).
