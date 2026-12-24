# Wave 57 — suite queue root-fixes + campaign resume slice (2026-12-24)

Status: **NOT GREEN — campaign INCOMPLETE.** Full-suite green remains
owed and is not claimed. The wave-56 queue of 18 is root-fixed in
the live tree (verified per file below); the campaign slice ran
from a pre-fix HEAD snapshot in parallel, so those fixes are NOT
inside the frozen chunk record until their chunks re-run.

## Campaign slice

Base `88dbad65` (wave 56). Snapshot isolated from concurrent
builders (`git archive HEAD` to
`~/workspace/suite-runs-w57/snapshot`, taken BEFORE this slice's
fixes; the live tree carried concurrent seasonal/browser-fleet/
control/parity edits during the run, none of which entered the
snapshot), frozen-plan campaign resumed in place
(`~/workspace/suite-runs-w38/campaign`):

```
env -i HOME=/tmp/w57-suite NM_HOME=/tmp/w57-suite/nm \
  ~/workspace/nomorals-sandbox/venv/bin/python \
  ~/workspace/suite-runs-w57/snapshot/scripts/suite_shards.py \
  --root ~/workspace/suite-runs-w57/snapshot \
  --python ~/workspace/nomorals-sandbox/venv/bin/python \
  --out ~/workspace/suite-runs-w38/campaign \
  --shards 6 --parallel 2 --chunk-files 15 --chunk-timeout 600 \
  --deadline-seconds 540 --resume
```

Result: exit 2 INCOMPLETE, **87/156 chunks, 1,269/2,279 files,
executed 26,737, passed 26,055, failed 469, errors 28, skipped 185,
wall 577 s** (was 84/156, 1,224 files, 25,836 executed, 454 failed,
28 errors, 183 skipped). Delta this slice: +3 chunks, +45 files,
+901 executed, +884 passed, +15 failed, +0 errors, +2 skipped.
Recorded totals still carry pre-fix failures inside frozen chunk
summaries until those chunks re-run.

Environment note: `/tmp` (512M tmpfs) was 100% full at slice start
(stale wave-54/55 scratch); ~467M was freed mid-run. Early chunk
writes under `HOME=/tmp/w57-suite` may have hit ENOSPC; no chunk
failure this slice is attributed to it, but it is named honestly.

New chunks:

- shard3-chunk005: failed, 292 executed, 287 passed, 3 failed,
  2 skipped, 356 s.
- shard3-chunk006: failed, 303 executed, 300 passed, 3 failed,
  201 s.
- shard4-chunk002: failed, 306 executed, 297 passed, 9 failed,
  263 s (`test_morning_pulse` 68 s of it).
- shard0-chunk021 re-ran its bisected leaves again: 295/295 passed,
  but the chunk still records `timeout` — the single-file leaf
  `tests/test_infrastructure.py` again produced 0 executed and was
  killed at its leaf budget. It remains in the incomplete list.

Frozen-plan note: 646 test files added since the campaign started
are NOT in this campaign (2,925 `test_*.py` on disk in the snapshot
vs 2,279 planned); they belong to the next campaign.

## Wave-56 queue (18) — root-fixed, law settled per class

All fixes verified in the isolated sandbox venv
(`env -i`, workspace HOME) against the live tree. No quarantine,
no suppression; in each class the wrong side moved.

- **infra_seams 6 — fixture declarations.** `slow` now declares
  `capability="fs.read", read_only=True` and `effect` declares
  `capability="db.write"` (strict registry law). First attempt
  `capability="none"` proved the call-time half of the law:
  capability-less tools are deny-closed unless allowlisted, and a
  bare registry holds no grants — so the parking-seam registries
  run `enforce=False` (the seam under test is parking, not
  capability enforcement), same shape as the idempotency seam.
  File green: with stat_buttons, 23 passed.
- **stat_buttons_edit 5 (+1 masked sibling).** 4 glyph pins now
  NFKC-fold before matching. The semantic 5th: display
  `session_edit` is True by deliberate law — a Back tap from the
  profile whose tap stamp is lost must find the recorded message
  instead of spawning a second sheet, and with nothing recorded
  the opener still posts fresh (`live_session.edit_target` rule
  3). Pin moved to assert True with the reason. Masked sibling
  behind the glyph assert: Analysis button data is now
  `"game analysis from:stats"` (source token; back returns to
  stats) — pin updated.
- **narrated_video 3 — scanner root cause, pins unchanged.** The
  snippet did not grow: `_tagged_reply`'s signature wrapped, and
  the test's source scanner counted the continuation line
  `buttons=None):` as a body line (5→6). Scanner now skips
  signature continuation by paren balance; the trace is the real
  5 body lines again. Whole file green (11 passed, ~182 s).
- **group_cleanup 2 — dry-run law.** Bare `/rminactive` is a
  dry-run scan with confirm-token removal (registry law, wave
  17); the test predated the wiring and expected immediate
  removal. Test now pins the full flow: 210d scan reports
  "inactive past 210d: none" + active count, removes nobody;
  default scan shows window 90d, the Ghost candidate, "dry run —
  nothing removed", zero adapter calls; the confirm button's
  token then removes exactly Ghost (ban/unban, `left_ts` set).
  Usage copy root-fixed in `runtime_group.py`: the bad-days usage
  line again names the default ("default 90 days, or the group's
  setting", from `DEFAULT_INACTIVE_DAYS`) at the point of error.
  Whole file green (27 passed).
- **idempotency 1 — default-store law.** Omitted `idempotency`
  builds a store from the context db (dedupe ON by default);
  explicit `idempotency=None` is the opt-out always-execute path
  (sentinel `_IDEMPOTENCY_UNSET` in `missions/runner.py`). Test
  split to pin both sides: default runner dedupes, explicit None
  executes every time. Whole file green (17 passed).
- **whatsapp_bootfix 1 — cmdsilence law, not a regression.** A
  stale owner slash command never executes and never detonates
  as the catalog; it gets exactly ONE honest away-notice line
  (cmdsilence S7, `test_cmdsilence_owner_commands.py`), deduped
  by answer claim; stale non-commands stay silent. Pin updated
  to the law and strengthened: one notice, no command menu in
  it, `stale_held` counted, redelivery does not repeat it.
  `RuntimeBootfixTests` green (5 passed; whole file not re-run —
  its only campaign failure was this pin).

Files touched: `tests/test_infra_seams.py`,
`tests/test_stat_buttons_edit.py`, `tests/test_narrated_video.py`,
`tests/test_group_cleanup.py`, `tests/test_idempotency.py`,
`tests/test_whatsapp_bootfix.py`, and one usage line in
`nomorals/agents/partner/runtime_group.py`. Nothing in
browser_fleet, control, parity, seasonal, registry_census, or
counts docs.

## New-failure queue (15, classified, not fixed)

- **presp2_menus 6** (shard4-chunk002): decorative-glyph variant
  drift — pins expect `𝓋ℴ𝒾𝒸ℯ`/`𝓂ℯ𝒹𝒾𝒶` letterforms, render now
  emits `𝓿𝓸𝓲𝓬𝓮`/`𝓶𝓮𝓭𝓲𝓪` (NFKC-fold class, wave-49/55); plus
  stranger-home prose tail (`🌱 new here?…`) now appended, and
  `_FakeRec` has no `label` attribute ×2 (fixture drift against a
  widened record shape).
- **gapfix_launcher_assets 3** (shard3-chunk005): `craftlauncher`
  tool calls return an outcome whose `value` is None
  (`TypeError: 'NoneType' object is not subscriptable` at the
  first subscript) — settle whether the call is denied/unconfirmed
  under current registry law or the tool regressed.
- **wave35_platform 2** (shard3-chunk006): catalog counts /
  promoted-rows dict drift, and a gap service now reports
  `implemented` where the pin expects `partial` — verify the
  service really is implemented before moving the pin.
- **ws4p1_explore_substrate 2** (shard4-chunk002): explore tool
  run/status and production-registry registration pins failing —
  same registry-law family as launcher_assets; settle together.
- **studio_color 1** (shard3-chunk006): scopes tool registered
  but run returns not-ok (`assert False`).
- **booksprobe_deadline 1** (shard4-chunk002), semantic:
  `test_bad_deadline_rejected` — `SearchError` not raised for a
  bad deadline; either validation loosened deliberately or a
  real validation regression. Settle law first.

## Owed (named, not claimed)

69 chunks remain in the frozen record (including
shard0-chunk021's timeout leaf `test_infrastructure.py`); recorded
469-failure + 28-error totals include pre-fix classes (including
the 18 fixed above) until chunks re-run; the 15 failures above
are queued, not fixed; the next campaign must include post-plan
test files (2,925 on disk vs 2,279 planned, 646 excluded by the
frozen plan); slow roots named this slice: `test_morning_pulse`
(68 s), `test_narrated_video` (~182 s standalone),
`test_infrastructure.py` (leaf timeout, 0 executed); full-suite
green.
