# Wave 51 — Suite queue 12 root-fixed + campaign resume

Base `a54668e7` (wave 50). Queue reproduced isolated first
(env -i, sandbox venv `~/workspace/nomorals-sandbox/venv`,
separate HOME/NM_HOME/TMPDIR): exactly the 12 recorded
failures — gapfix_braindispatch3 3, gapfix_lookup_rebuild 4,
trial_failures 5. Snapshot isolated from concurrent builders
(`git archive HEAD` to `~/workspace/suite-runs-w51/snapshot`
+ this builder's five files overlaid), frozen-plan campaign
resumed in place (`~/workspace/suite-runs-w38/campaign`),
`--shards 6 --parallel 2 --chunk-files 15 --chunk-timeout 600
--deadline-seconds 480 --resume`, sandbox venv.
**VERDICT INCOMPLETE — NOT GREEN: 68/156 chunks, 991/2,279
files, 20,913 executed, 20,350 passed, 374 failed, 15 errors,
174 skipped, 612s wall** (was 63/156, 918 files, 19,319
executed, 329 failed). Full-suite green remains owed and is
not claimed. New chunks: shard2-chunk016 (3 failed),
shard2-chunk017 (299/299 passed), shard2-chunk018 (20
failed), shard0-chunk022 (1), shard0-chunk023 (1);
shard0-chunk021's bisected leaves finally executed under the
timeout summary (295 executed, 20 failed — games_spine
`social.play` capability class + parity_g2 private-lane
class). Post-plan test files belong to the next campaign.

## Queue 12 root-fixed (not quarantined)

- **braindispatch3 run-command bridge** (loop never reached
  the fake runtime): the tool observation was a capability
  denial — `actor 'owner' lacks 'agent.spawn'`. Root: the
  test's bridge context was a bare `SimpleNamespace` with no
  `capabilities`, and bare contexts are deny-closed by design
  (CR-7; the actor label never mints a grant). Production
  runs under `AgentContext`, whose default is
  `CapabilitySet.all()`. The fixture now mirrors the owner
  context; product gate unchanged. The wave-51 pin proves
  both sides through the real registry gate (owner grant
  runs, bare context denied, runtime untouched).
- **braindispatch3 intent mapping** (`build` is not None):
  `build` gained a live slash twin (`_control_build`) after
  the pin was written; `intent_command_kind` derives from
  the chain, so it correctly returns `"build"`. Pin flipped
  to the live law; the stale no-twin example list in the
  `intent_command_kind` docstring corrected.
- **braindispatch3 needs-brain without brain object**: the
  gate now appends the central honest note (H-2) instead of
  presenting raw hands output as complete. Pin asserts hands
  ran + undigested note + dispatched, not bare equality.
- **gapfix_lookup_rebuild 4** (Seen/Num/Public/Stranger):
  the dossier styles display names in decorative script
  (`𝒮ℯℯ𝓃 𝒰𝓈ℯ𝓇`); content pins asserted plain bytes — the
  wave-49 decorative-heading class. Pins NFKC-fold before
  matching (`_fold` helper); product styling stands.
- **trial_failures 5** (`FileExistsError` on shard tmp
  `home`): the autouse fixture set `NM_HOME=tmp_path/"home"`
  and `clear_failures()` materialises that directory, so
  tests building their own vault/flow home at the same path
  died on `mkdir` (and would have mixed ledger files into
  vault homes). Fixture namespace moved to `tmp_path/
  "nm-home"`; no test relied on the shared path.

## Tests

`tests/test_wave51_suite.py` (4 tests) — run_command owner
grant vs bare-context denial through the registry gate,
`build` live twin, decorative name NFKC fold, trial fixture
namespace separation. Queue files whole + wave51, isolated:
**78 passed** (34s). Snapshot overlay check (wave51 + the
12 named nodes' classes): 29 passed. Note: the recorded
campaign totals still carry the queue-12 failures inside
shard2-chunk015's frozen summary — they clear when that
chunk re-runs in a future campaign; the isolated whole-file
runs above are the proof for this wave.

## Owed (named, not claimed)

88 chunks remain in the frozen record. New queue from this
resume (45, recorded, not fixed this wave — other surfaces):
shard2-chunk016 browser_solved_sessions 2 + wave21_suite_b
1; shard2-chunk018 smallmodels_phase2 13 (sklearn absent in
sandbox venv — named-skip class), wave8_community 4,
contentops_edit 2, registry_failures 1; shard0-chunk021
parity_g2 14 (private-lane delivery vs direct-reply pins),
games_spine 6 (`social.play` bare-context class, same root
family as the bridge fix); shard0-chunk022
gapfix_mission_render 1; shard0-chunk023 caps_slice30 1.
The recorded 374-failure + 15-error queue beyond that (most
earlier classes root-fixed in waves 41–51, recorded until
their chunks re-run); next campaign must include the
post-plan test files; full-suite green. Nothing here is
green at suite scale and nothing is claimed green.
