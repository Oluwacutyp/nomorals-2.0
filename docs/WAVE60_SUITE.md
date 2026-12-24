# Wave 60 — suite queue root-fixes + campaign resume slice (2026-12-24)

Status: **NOT GREEN — campaign INCOMPLETE.** Full-suite green remains
owed and is not claimed. The wave-59 queue of 7 is root-fixed in
the live tree (verified per class below); the campaign slice ran
from a pre-fix HEAD snapshot in parallel, so those fixes are NOT
inside the frozen chunk record until their chunks re-run.

## Campaign slice

Base `9a88b88b` (wave 59). Snapshot isolated from concurrent
builders (`git archive HEAD` to
`~/workspace/suite-runs-w60/snapshot`, taken BEFORE this slice's
fixes; concurrent arena/anticipation edits landed in the live
tree during the run, none entered the snapshot), frozen-plan
campaign resumed in place
(`~/workspace/suite-runs-w38/campaign`). HOME/NM_HOME under
`~/workspace` (`/tmp` is a 512M tmpfs):

```
env -i HOME=~/workspace/suite-runs-w60/home \
  NM_HOME=~/workspace/suite-runs-w60/home/nm PATH=/usr/bin:/bin \
  ~/workspace/nomorals-sandbox/venv/bin/python \
  ~/workspace/suite-runs-w60/snapshot/scripts/suite_shards.py \
  --root ~/workspace/suite-runs-w60/snapshot \
  --python ~/workspace/nomorals-sandbox/venv/bin/python \
  --out ~/workspace/suite-runs-w38/campaign \
  --shards 6 --parallel 2 --chunk-files 15 --chunk-timeout 600 \
  --deadline-seconds 540 --resume
```

Result: exit 2 INCOMPLETE, **96/156 chunks, 1,398/2,279 files,
executed 29,458, passed 28,712, failed 522, errors 28, skipped
196, wall 684 s** (was 92/156, 1,341 files, 28,223 executed,
27,525 passed, 475 failed, 28 errors, 195 skipped). Net delta:
+4 chunks, +57 files, +1,235 executed, +1,187 passed, +47
failed, +0 errors, +1 skipped. Recorded totals still carry
pre-fix failures inside frozen chunk summaries until those
chunks re-run.

Chunks run this slice:

- shard3-chunk011: failed, 300 executed, 291 passed, 9 failed,
  192 s. (new)
- shard3-chunk012: failed, 340 executed, 326 passed, 14 failed,
  218 s. (new)
- shard4-chunk004: failed, 299 executed, 291 passed, 8 failed,
  230 s. (new)
- shard3-chunk013: failed, 296 executed, 280 passed, 15 failed,
  1 skipped, 274 s. (new)
- shard0-chunk021 bisected again: 295 executed in leaves, 294
  passed, 1 failed (personal_bot doc/generator drift, below),
  but the chunk still records `timeout` — the single-file leaf
  `tests/test_infrastructure.py` again produced 0 executed and
  was killed at its leaf budget. It remains in the incomplete
  list.

Frozen-plan note: 652 test files added since the campaign started
are NOT in this campaign (2,931 `test_*.py` in the snapshot vs
2,279 planned); they belong to the next campaign.

## Wave-59 queue (7) — root-fixed, law settled per class

All fixes verified in the isolated sandbox venv (`env -i`,
workspace HOME) against the live tree. No quarantine, no
suppression, no skip-as-fix; in each class the wrong side moved.
No queue item touched arena/anticipation scopes or registry
counts/stale-numbers.

- **error_system_gaps 2 — test double was a bare MagicMock.**
  Production validation is right: `registry_default_grant` must
  be a real mode word, and a mock repr is a misconfiguration it
  should refuse. The doubles now state exactly what they have
  (`SimpleNamespace(error_system=None, settings=None)`), so the
  registry picks its documented defaults.
- **parity_g5 1 — fixture modelled neither surface.** The chat
  JID was the owner's own WhatsApp number (self-chat shape) but
  the sender was the Telegram owner id, so dispatch read a
  contact DM and correctly private-laned the personal reply
  away from the contact. The pin now models the real self-chat
  (sender = the paired WA identity, adapter-stamped
  `self_chat`), where the honest address-book answer lands in
  place. Contact-DM private-lane law unchanged.
- **video_gen 1 — production move died cross-device, fixture
  was non-hermetic.** `generate_video` moved the backend render
  into `out_dir` with `Path.replace` (bare rename): ComfyUI
  renders into its own tree/`/tmp`, `out_dir` may be another
  filesystem, rename dies EXDEV. Now `shutil.move` (copies
  across devices). The fake backend renders into its own
  tmp-tree home instead of shared `/tmp/fake.mp4`; the pin
  asserts the landed bytes and that the source moved.
- **dj_desk 1 — learned rung went dark without sklearn.**
  sklearn is a provisioned extra, not a precondition for
  learning: `llm/specialists.py` now carries a stdlib rung for
  the `logistic` backend (logistic regression / ridge from
  scratch, standardized features, deterministic split and
  accuracy/MAE metrics included), used whenever sklearn is not
  provisioned yet; sklearn stays the preferred rung where
  present, and tree/boosting backends still honestly report
  their missing package. The cue suggester trains and beats
  the code rule on a bare box; no skip.
- **group_expression 1 — the "unclaimed" double proved a
  claim.** The adapter double stamped the bot `administrator`
  on the userbot platform, so the §33a probe verified bot
  standing, the room became bot-claimed, and the welcome
  rightly fired. The pin now models a genuinely unclaimed
  room (`bot_status="member"`: not designated, bot not a
  verified admin) and asserts `claimed is False` beside the
  silence/GIF/suppression-audit pins. Claimed-room welcome law
  unchanged.
- **planning_p9 1 — status dropped its own evidence.**
  `slot_rows` flattened the last-run marker to `last_ts` /
  `last_delivered`, losing stages/elapsed/delivered_* — the
  facts the health view exists to show. The row now carries
  the full `last_run` marker dict beside the flattened fields.

Verification (isolated, live tree): the 7 queue nodes —
**7 passed**; whole adjacent files (`test_error_system_gaps`,
`test_video_gen`, `test_group_expression`,
`test_smallmodels_phase2`, `test_parity_g5`, `test_dj_desk`,
`test_planning_p9`) — **226 collected, 214 passed, 12 skipped,
0 failed** (skips are the pre-existing named optional-stack
legs, e.g. madmom/gradboost-without-sklearn).

Files touched (7 + this doc): production
`nomorals/llm/specialists.py`,
`nomorals/media_edit/video_models.py`,
`nomorals/agents/morning_pulse.py`; tests
`tests/test_error_system_gaps.py`, `tests/test_parity_g5.py`,
`tests/test_video_gen.py`, `tests/test_group_expression.py`.
Nothing in arena, anticipation, or registry counts. Left
uncommitted for the integrator.

## New-failure queue (47, classified, not fixed)

From shard3-chunk011/012/013, shard4-chunk004, and the
shard0-chunk021 leaf bisect:

- **maker_tools 5** (shard3-chunk011): maker list/menu drift —
  new makers (`productshot`, `imgedit`, `flyer`) not in the
  pinned list group, WhatsApp menu over the 65,536-char cap
  (82,469), qr/couplepp/shorturl pool-down copy not surfacing.
- **voice_note_routing 4** (shard3-chunk011): reply shape drift
  — handler returns a list where the pin (and a join) expects
  text; transcribed/untranscribed routing pins read the tuple
  wrong.
- **gapfix_job_system 10** (shard3-chunk012): one root — job
  dispatch refuses `principal token duplicates the owner
  token` across submit/poll/cancel/webhook/wallet/docs pins;
  fixture token wiring vs the duplicate-token guard.
- **case_godtier 1** (shard3-chunk012): spy pool count drift
  (68 != 69).
- **connectors_plaid_failures 1** (shard3-chunk012): vault
  double missing `list_all` the crash path now reads.
- **gapfix_voice_composition 1** (shard3-chunk012): audiobook
  chapter renders in 1 `synthesize_long` call, pin expects
  chunking (>= 2).
- **ws3p3_platform_truth 1** (shard3-chunk012): weekly default
  platform set grew (instagram et al.) past the pinned set.
- **label_slice4 9** (shard3-chunk013): optional-stack class —
  no DiffSinger voicebank / onnxruntime / fluidsynth binary /
  soundfont under the isolated campaign HOME, plus a live
  archive.org search returning [] and a soundfont download
  SSL failure; hermetic-probe treatment like label_slice3.
- **groupdup_fix 4** (shard3-chunk013): arbitration defers
  where the pin expects handle (non-game + unknown group
  commands), game-list reply shape/escaping drift, WhatsApp
  game keyboard missing `game rematch`.
- **fix17_weaknesses 2** (shard3-chunk013): wisdom-ingest
  trigger handler not firing; archive.org film search empty
  (same live-search class as label_slice4).
- **gapfix_fileopen 7** (shard4-chunk004): open-document note
  not replacing the bare file note; no-model digest/ask-first
  paths returning None/empty where pins expect the digest and
  "What's this?".
- **d16p4_send_long_routing 1** (shard4-chunk004): long-output
  intro/recovery copy drift (`nothing is cut` missing).
- **personal_bot 1** (shard0-chunk021 leaf): help doc vs
  generator drift (trial-account signup wording).

## Owed (named, not claimed)

60 chunks remain in the frozen record (including
shard0-chunk021's timeout leaf `test_infrastructure.py`);
recorded 522-failure + 28-error totals include pre-fix classes
(including the 7 fixed above) until chunks re-run; the 47
failures above are queued, not fixed; the next campaign must
include post-plan test files (2,931 in snapshot vs 2,279
planned, 652 excluded by the frozen plan); full-suite green.
