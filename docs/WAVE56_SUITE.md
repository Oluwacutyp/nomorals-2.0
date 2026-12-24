# Wave 56 — suite campaign resume slice (2026-12-24)

Status: **NOT GREEN — campaign INCOMPLETE.** Full-suite green remains
owed and is not claimed. No code was fixed in this slice; the new
failures below are classified as a queue for a later wave.

## Campaign slice

Base `8281da8f` (wave 55). Snapshot isolated from concurrent
builders (`git archive HEAD` to
`~/workspace/suite-runs-w56/snapshot`; the live tree carried
concurrent seasonal/browser-fleet edits during the run, none of
which entered the snapshot), frozen-plan campaign resumed in place
(`~/workspace/suite-runs-w38/campaign`):

```
env -i HOME=/tmp/w56-suite NM_HOME=/tmp/w56-suite/nm \
  ~/workspace/nomorals-sandbox/venv/bin/python \
  ~/workspace/suite-runs-w56/snapshot/scripts/suite_shards.py \
  --root ~/workspace/suite-runs-w56/snapshot \
  --python ~/workspace/nomorals-sandbox/venv/bin/python \
  --out ~/workspace/suite-runs-w38/campaign \
  --shards 6 --parallel 2 --chunk-files 15 --chunk-timeout 600 \
  --deadline-seconds 540 --resume
```

Result: exit 2 INCOMPLETE, **84/156 chunks, 1,224/2,279 files,
executed 25,836, passed 25,171, failed 454, errors 28, skipped 183,
wall 568 s** (was 81/156, 1,180 files, 24,936 executed, 436 failed,
28 errors, 182 skipped). Delta this slice: +3 chunks, +44 files,
+900 executed, +881 passed, +18 failed, +0 errors, +1 skipped.
Recorded totals still carry pre-fix failures inside frozen chunk
summaries until those chunks re-run.

New chunks:

- shard3-chunk003: failed, 298 executed, 293 passed, 4 failed,
  1 skipped, 176 s.
- shard3-chunk004: failed, 299 executed, 290 passed, 9 failed,
  389 s (`test_narrated_video` alone 181 s of it).
- shard4-chunk001: failed, 303 executed, 298 passed, 5 failed,
  296 s (`test_slice18_cli_tools_coverage` 182 s of it).
- shard0-chunk021 re-ran its bisected leaves again: 295/295 passed,
  but the chunk still records `timeout` — the single-file leaf
  `tests/test_infrastructure.py` again produced 0 executed and was
  killed at its 120 s leaf budget. It remains in the incomplete
  list; that file is the named slow/hanging root for this chunk.

Frozen-plan note from the runner: 642 test files added since the
campaign started are NOT in this campaign (2,921 `test_*.py` on
disk in the snapshot vs 2,279 planned); they belong to the next
campaign.

## New-failure queue (18, classified, not fixed)

- **infra_seams 6** (shard3-chunk004): strict registry law class
  (wave-51/55) — fixture tools `slow` (2, background-jobs seam) and
  `effect` (4, idempotency seam) declare empty capability and are
  refused: "declare a real capability, or capability='none' with
  read_only=True". Fixture declaration fix, same shape as the
  wave-55 redteam register pin.
- **stat_buttons_edit 5** (shard4-chunk001): 4 are the decorative-
  glyph class (wave-49/55) — spend/reason copy renders mathematical
  digits (`Mana +𝟙 → 𝟙 (𝟙𝟜 unspent left)`, `only 𝟘 unspent`) while
  pins match plain digits; NFKC-fold before matching. The 5th is
  separate and semantic: `test_display_declares_stats_session_on_telegram`
  asserts False, got True — display now declares a stats session on
  Telegram; verify intended declaration law before touching the pin.
- **narrated_video 3** (shard3-chunk004): the narrated code-trace
  source snippet grew from 5 to 6 lines (the mention/actionable
  reply path); segment-count and trace pins still assert 5. Pin
  drift against real source, not a narration defect on its face.
- **group_cleanup 2** (shard3-chunk003): `/rminactive` copy pins —
  the empty-scan report no longer contains "nothing to remove"
  (it now reports coverage/inactive-none/active counts), and the
  usage line no longer names the "90 days" default. Verify the
  default-window law is still surfaced somewhere before re-pinning.
- **idempotency 1** (shard3-chunk003):
  `test_no_idempotency_store_executes_every_time` — a runner built
  with no store now carries a default `IdempotencyStore` instead of
  `None`. Default-behavior drift; decide whether no-store must stay
  possible (executes-every-time) or the pin moves to the new law.
- **whatsapp_bootfix 1** (shard3-chunk003), highest semantic
  weight: `test_stale_help_is_observed_never_answered` — a stale
  WhatsApp `/help` from while Devon was away now gets an
  away-notice reply ("that command arrived while I was away…")
  instead of silence. Either an intended bootfix behavior change
  the pin predates, or a stale-command answering regression;
  settle the law first, then fix the side that is wrong.

## Owed (named, not claimed)

72 chunks remain in the frozen record (including shard0-chunk021's
timeout leaf `test_infrastructure.py`); recorded 454-failure +
28-error totals include pre-fix classes until chunks re-run; the
18 failures above are queued, not fixed; the next campaign must
include post-plan test files (2,921 on disk vs 2,279 planned, 642
excluded by the frozen plan); slow roots named this slice:
`test_narrated_video` (181 s), `test_slice18_cli_tools_coverage`
(182 s), `test_infrastructure.py` (leaf timeout, 0 executed);
full-suite green.
