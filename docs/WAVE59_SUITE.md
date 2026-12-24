# Wave 59 — suite queue root-fixes + campaign resume slice (2026-12-24)

Status: **NOT GREEN — campaign INCOMPLETE.** Full-suite green remains
owed and is not claimed. The wave-58 queue of 4 is root-fixed in
the live tree (verified per file below); the campaign slice ran
from a pre-fix HEAD snapshot in parallel, so those fixes are NOT
inside the frozen chunk record until their chunks re-run.

## Campaign slice

Base `7be87464` (wave 58). Snapshot isolated from concurrent
builders (`git archive HEAD` to
`~/workspace/suite-runs-w59/snapshot`, taken BEFORE this slice's
fixes; concurrent connectors/accounts/trial/family edits landed
in the live tree during the run, none entered the snapshot),
frozen-plan campaign resumed in place
(`~/workspace/suite-runs-w38/campaign`). HOME/NM_HOME under
`~/workspace` (`/tmp` is a 512M tmpfs):

```
env -i HOME=~/workspace/suite-runs-w59/home \
  NM_HOME=~/workspace/suite-runs-w59/home/nm PATH=/usr/bin:/bin \
  ~/workspace/nomorals-sandbox/venv/bin/python \
  ~/workspace/suite-runs-w59/snapshot/scripts/suite_shards.py \
  --root ~/workspace/suite-runs-w59/snapshot \
  --python ~/workspace/nomorals-sandbox/venv/bin/python \
  --out ~/workspace/suite-runs-w38/campaign \
  --shards 6 --parallel 2 --chunk-files 15 --chunk-timeout 600 \
  --deadline-seconds 540 --resume
```

Result: exit 2 INCOMPLETE, **92/156 chunks, 1,341/2,279 files,
executed 28,223, passed 27,525, failed 475, errors 28, skipped
195, wall 895 s** (was 89/156, 1,298 files, 27,257 executed,
26,576 passed, 468 failed, 28 errors, 185 skipped). Net delta:
+3 chunks, +43 files, +966 executed, +949 passed, +7 failed,
+0 errors, +10 skipped. Recorded totals still carry pre-fix
failures inside frozen chunk summaries until those chunks re-run.

Chunks run this slice:

- shard3-chunk009: failed, 296 executed, 292 passed, 4 failed,
  351 s. (new)
- shard4-chunk003: failed, 299 executed, 287 passed, 2 failed,
  10 skipped, 310 s. (new)
- shard3-chunk010: failed, 296 executed, 295 passed, 1 failed,
  544 s. (new)
- shard0-chunk021 bisected again: 295/295 passed in leaves, but
  the chunk still records `timeout` — the single-file leaf
  `tests/test_infrastructure.py` again produced 0 executed and
  was killed at its leaf budget. It remains in the incomplete
  list.

Frozen-plan note: 650 test files added since the campaign started
are NOT in this campaign (2,929 `test_*.py` in the snapshot vs
2,279 planned); they belong to the next campaign.

## Wave-58 queue (4) — root-fixed, law settled per class

All fixes verified in the isolated sandbox venv (`env -i`,
workspace HOME) against the live tree. No quarantine, no
suppression; in each class the wrong side moved. No queue item
touched connectors/accounts/trial/family scopes.

- **agents_agent_loop_failures 1 — test double was stale.**
  Production is right: `CoreMind.decide(text, *, live_game,
  allow_model, message=None)` and `run_loop` deliberately passes
  `message=` so the multi trigger can see a quoted command
  (helpdup2). The test's `DecideMind.decide` predated the kwarg.
  Double now mirrors the real signature, records the message,
  and the pin asserts the exact message object rode through.
  (Sibling checked: `test_agent_loop.py`'s double already takes
  `**_kw`; benchmark's double is never called with `message=`.)
- **caps_slice29 1 — live constants reusing generic dead names,
  not resurrections.** `_MAX_ROWS = 25` in arena/rich_list.py is
  read at both row-capping sites; `MAX_ROWS = 8` in
  designux/wave47_emission.py caps packet rows at its use site.
  Neither is the deleted travel.refresh / cad.solver copy, and
  the module-attribute asserts still prove those copies gone.
  The word-grep survivor list now carries these two as exact,
  documented exceptions beside the DAILY_STREAK_CAP deletion
  record (sorted, so rglob order cannot flake it); any other
  file using a deleted name still fails.
- **label_slice3 2 — both non-hermetic tests, not product
  breaks.** (a) Pitch-score: `_score_arrays` is pure frame math
  over `sample_rate`/`hop_size`/phoneme table, but the test
  constructed the real `DiffSingerBackend`, gating the pin on an
  optional voicebank + onnxruntime absent under the isolated
  campaign HOME. The test now builds the instance without
  `__init__` and supplies exactly the state the method reads
  (production defaults 44100/512, minimal table); assertions
  unchanged, no skip. (b) Chain bed delegation: at
  `quality_level="high"` the DSP producer (0.45) honestly fails
  the 0.6 bar, so on a box without ACE-Step routing skips the
  bed before it can delegate — correct product behaviour, and
  not a missing-bank cascade. The test now injects the probes
  `run_chain` exposes for this (`bed_probe=["full"]`,
  `vocal_probe=False`), pinning delegation hermetically.

Verification (isolated, live tree): the 4 queue nodes —
**4 passed**; `test_agents_agent_loop_failures.py` +
`test_caps_slice29.py` whole files — **36 passed**;
`test_label_slice3.py` whole file — **38 passed**.

Files touched (3, all tests):
`tests/test_agents_agent_loop_failures.py`,
`tests/test_caps_slice29.py`, `tests/test_label_slice3.py`, plus
this doc. Nothing in connectors, accounts, trial, family, chat
words, or registry counts. Left uncommitted for the integrator.

## New-failure queue (7, classified, not fixed)

From shard3-chunk009/010 and shard4-chunk003:

- **error_system_gaps 2** (shard3-chunk009): MagicMock settings
  leak into registry validation —
  `registry_default_grant` receives a mock repr instead of one
  of `('none', 'all', 'explicit', 'context')`; fixture/double
  drift against the grant validation.
- **parity_g5 1** (shard3-chunk009): composed `/addcontact` on
  WhatsApp answers with the private-lane refusal instead of the
  honest address-book copy the pin expects.
- **video_gen 1** (shard3-chunk009): `Invalid cross-device link`
  hardlinking `/tmp/fake.mp4` into the workspace TMPDIR —
  hermetic-fixture class (fixture should live under tmp_path).
- **dj_desk 1** (shard4-chunk003): cue suggester asserts
  `trained`, backend honestly `unavailable` — sklearn absent in
  the venv (optional-stack gating class).
- **group_expression 1** (shard4-chunk003): welcome message sent
  in an unclaimed room where the pin expects silence.
- **planning_p9 1** (shard3-chunk010): pulse tool status dict
  missing `last_run` key.

## Owed (named, not claimed)

64 chunks remain in the frozen record (including
shard0-chunk021's timeout leaf `test_infrastructure.py`);
recorded 475-failure + 28-error totals include pre-fix classes
(including the 4 fixed above) until chunks re-run; the 7
failures above are queued, not fixed; the next campaign must
include post-plan test files (2,929 in snapshot vs 2,279 planned,
650 excluded by the frozen plan); full-suite green.
