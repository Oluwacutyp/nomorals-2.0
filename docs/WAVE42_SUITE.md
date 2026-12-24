# Wave 42 — Suite campaign: frozen-plan resume, queue classes closed

Base `18921f32` (wave 41). Campaign resumed on a snapshot
refreshed to the wave-41 tree, `--resume`, deadline 600s,
parallel 2, chunk timeout 600s.
**VERDICT INCOMPLETE: 33/156 chunks, 477/2,279 files,
9,882 executed, 9,659 passed, 171 failed, 15 errors,
37 skipped, 673s wall** (was 26/156, 374 files, 7,750
executed, 124 failed). Full-suite green remains owed and
is not claimed. The wave-41 timeout chunk
`shard0-chunk008` completed via bisect: 299 executed,
294 passed, 5 failed — the songrecon root fix held under
contention. 578 test files added since campaign start are
not in this campaign's frozen plan; they belong to the
next campaign, named at resume.

## Frozen-plan resume (the resume root)

Resume used to abort with "plan mismatch" whenever the
tree changed since campaign start: LPT chunk assignment is
weight-sensitive, so one edited test file (or any new
file) reshuffled the plan under recorded results. That
made cross-wave campaign resume impossible without
discarding progress — exactly the workflow every wave
needs.

`scripts/suite_shards.py:run_campaign` now treats the
stored plan as the campaign's identity: shard shape must
match and every stored file must still exist (both refuse
by name), but gained files are named and left to the next
campaign, and chunk assignment/weights are frozen from
`plan.json` instead of recomputed. Recorded chunk results
stay comparable across tree refreshes.

## Queue classes root-fixed (not quarantined)

- **Capability-context class** (security batch wire 7,
  designcraft, craftanything): the deny-closed registry
  refused tool calls because test/parity contexts carried
  no owner grant. Contexts now carry
  `CapabilitySet.all()` explicitly (materialcraft sibling
  shape) — in `test_gapfix_security_batch_wire.py`,
  `test_gapfix_designcraft.py`,
  `test_gapfix_craftanything.py`, and product code
  `nomorals/agents/craftanything/parity.py` (its parity
  registry ran real tools with no grant).
- **Empty-capability probes**: `probe_readonly` (test) and
  `probe_overlimit` (product parity) registered with
  `capability=""`, which the registry now refuses at
  registration. Both declare `fs.read`. This class
  accounted for 15 setup errors in `shard1-chunk011`.
- **Attribution-clone absence** (designcraft,
  craftanything): upstream clones absent on this box;
  pins skip by name with checked==0 asserted, never a
  silent pass, never a false failure for absence
  (materialcraft shape).
- **Stale pins**: craftanything tool count 786 → census
  1180; wave-27 wiring implemented count 10 → 59.
- Re-run green on the wave-42 tree: gapfix_workflow,
  studio, gapfix_wedge (queue files whose campaign
  failures no longer reproduce), security_batch_wire,
  designcraft, craftanything, cadcraft.

## Tests

`tests/test_wave42_suite.py` — frozen-plan resume
tolerates tree refresh (new file named, identity kept),
shape change refuses, missing stored file refuses,
capability-context class pins.

## Owed (named, not claimed)

123 chunks remain; the 171-failure + 15-error queue
beyond the classes above (incl. video_download,
k4a SDK absence, discordrelay, animato, browser_launch
playwright absence from the new chunks); next campaign
must include the 578 post-plan test files; full-suite
green. Nothing here is green at suite scale and nothing
is claimed green.
