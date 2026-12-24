# Wave 34 — suite campaign slice (builder A, 2026-12-23)

Base `8931a8bd`. Campaign on a snapshot (`git archive 8931a8bd`
→ `~/workspace/suite-runs-w34/snapshot`), isolated (sandbox venv,
`env -i`, isolated HOME/NM_HOME/TMPDIR), `--shards 4 --parallel 2
--chunk-files 25 --chunk-timeout 800 --deadline-seconds 540`.

Advance, not replay: `--files-from` excluded the 111 files the
wave-32 campaign already executed, so this slice covers NEW
territory instead of re-running chunk 0. Plan 2,718 files /
112 chunks. Result: **3/112 chunks, 69/2,718 files, executed
1,544, passed 1,525, failed 18, errors 0, skipped 1, wall 769 s,
exit 2 INCOMPLETE — suite NOT GREEN, not claimed green.**
Resume: `scripts/suite_shards.py --root <snapshot> --out
~/workspace/suite-runs-w34/campaign --files-from
~/workspace/suite-runs-w34/files-todo.txt --shards 4 --parallel 2
--chunk-files 25 --chunk-timeout 800 --resume`.

## Queue 18 — all root-fixed (8 files)

Product fix (1 root, 4 failures): **parity funnel silent-success.**
`assess_reply`/`guard_reply` in `nomorals/social/chat/parity.py`
did not know `expression.MEDIA_DELIVERED_KINDS` /
`REACTION_GIF_COMMANDS`, so a landed /react (silent by contract —
the reaction WAS the reply) was converted into a false
"/react ran but produced no reply — that's a bug" line posted in
the room. The runtime #32 guard already exempted these kinds;
the funnel now reads the same registry (lazily, cached; module
stays pure at import). Genuinely silent kinds still fail. New
unit pin in `test_parity_g1.py`.

Parity G1 forward (6): /forward is personal-scope + this-chat,
so the composed contract is pinned (wave-33 pattern): verb fires
from the room, confirmation/refusal delivered to the owner's
private lane (bridge `send` to owner carrying the full text),
room sees only the pointer, personal text absent from the room.
Root of the campaign's "private lane refused": the Baileys burst
guard (5 sends/60 s) held the private-lane send after the react
pins' progress sends — honest pacing in production, noise
against the fake bridge. Rig lifts `BURST_MAX` for the module
and restores it (parity9/10 pattern; guard pinned in
test_gapfix_baileys_guard/cap).

Stale pins / harness doubles (product correct, assertions kept
or strengthened):

- `test_cli_command_center`: `installed` requires a subaction;
  dummy `["list"]` added (same class as prior dummies).
- `test_duel_parity`: level-3 award auto-spends 6 points
  balanced (+3 stamina) before the kit's +8, so stamina 11 →
  max_hp 50+8+66=124. `stat_stamina` now pinned too.
- `test_gapfix_craftlibs` clip: default is unlimited by design
  (no artificial cap); pin now covers unlimited default AND
  opt-in `NM_CRAFTLIBS_MAX_PROMPT_CHARS=2000` clip.
- `test_gapfix_craftlibs` attribution: hermetic accounting —
  verified + honestly-skipped (named reason) == all 30 assets,
  devon lineage files exist, verified>0 when the upstream clone
  is present. No silent pass, no false failure in a snapshot.
- `test_wave14g`: `grant_for_tool(tool, args)` double updated to
  the args-aware signature (both call sites; sibling grep clean).
- `test_wave17_threadpool_farm`: idle ticker now registers the
  wave-19 anticipation + tech-radar jobs (exact 8-name list
  pinned); completion pinned for file-index/module-warm only
  (long-interval jobs: registration, not wall-clock).

Triage / derived docs (2):

- `test_slice14_duplicate_class_names`: 82 new duplicate names
  from waves 25–33 departments triaged into the allow-list with
  per-home shape evidence (fields/bases, external refs, collision
  check); stale `UnifiedScheduler` removed. One real same-file
  multi-home import: `Actor` (stickers vs themes, identical
  shape) — separate function scopes in wave26_commands, noted as
  a unification candidate, not rubber-stamped. Department
  boilerplate (`Specialist` ×32, `_Metrics` ×21,
  `DepartmentStateStore` ×3) likewise recorded distinct with
  evidence; unification is a department-slice job, not suite.
- `test_audit_fix_docs`: ARCHITECTURE §1 diagram regenerated
  from `LAYERS` — L4 gained `arena`, `designux`, `platform_gaps`
  (133 packages / 175 pins / 71 grandfathered unchanged).

Adjacent find (pre-existing on base, verified against pristine
parity.py): `test_wave20_parity_remedies` matrix counts repinned
— catalog grew to 925 kinds × 13 surfaces = 12,025 cells
(works 6386 / degraded 3696 / platform-limited 1943 / missing 0,
gate passes).

## Verification (isolated, snapshot + fixed files copied in)

Addressed 8 files: **272 passed, exit 0.** Adjacent
wave18/19/20 parity + baileys guard/cap: **111 passed.**
No push, no commit, no shared wiring files, no census.
Integrator: SUITE_RUNTIME entry + census counts (925 kinds)
are yours; parallel builders' new commands/classes will drift
the wave20 counts and slice14 allow-list again — repin at merge.
