# Wave-28 — suite queue35 root-fix + campaign slice (builder D, 2026-12-23)

Status: **NOT GREEN — campaign INCOMPLETE.** Base `56aef927` (wave 27).
Other builders edited the main tree in parallel (arena/transport/home/
ladder + `social/chat/control.py`), so the campaign ran on a snapshot
(`~/workspace/suite-runs-w28/snapshot` = `git archive 56aef927` + this
builder's suite-fix files; `runtime.py` carries only the dedupe-ledger
hunk). Isolated env throughout (venv, `env -i`, isolated HOME).

## Wave-27 queue: 35/35 addressed (26 failed + 9 errors reproduced first)

Reproduced standalone: 10 failed/89 passed (priority set) +
16 failed/9 errors/124 passed (rest). After fixes, the 14 queue files:
**241 passed, 11 skipped, 0 failed** (9 apkforge_a3 env skips by name,
2 webnav live-gated). No assertion weakened, nothing quarantined.

### Leakage-shaped / identity rule (wave3 + telegram gate + owner priority)
The 2026-12-22 owner correction (identity + audience) superseded the
surface veto these tests pinned. Owner DM on telegram-bot = private
audience, full owner context/commands/owner pool; stranger DM and
groups stay restricted — now pinned explicitly on both sides.
- wave3_adoption: restricted param is now stranger telegram-bot DM;
  owner telegram-bot DM added to ungated parametrize.
- telegram_bot_public_gate: owner /model /upgrade /start run (mocked
  handle_control), stranger /model + /start denied "just for the
  owner" with handle_control never called; unknown slash gets the
  helpdesk did-you-mean card, brain never called. No control.py edit
  needed — the gate behavior is correct under the identity rule.
- gapfix_owner_priority: gated-owner rides partner-owner; group lanes
  named again (below).

### Product root fixes
- **double_send_apps**: parity dedupe ledger lived under process
  NM_HOME, so separate-home runtimes suppressed each other's
  private-lane deliveries (answer never sent, pointer only). Ledger
  now under the runtime's settings home. Test counts answer vs
  pointer separately and pins answer chat = owner DM, pointer = room.
- **dbstal_fix**: `_last_guard_timeout` was thread-local but set on a
  lane worker; caller/alert read None. Instance-level now, record
  carries job_id/job_name.
- **owner_priority thread names**: shared farm threads (nm-farm-N)
  erased lane identity; PriorityLaneExecutor renames the thread to
  its prefix (nm-group-N) for the job's duration, restores after.
- **apkforge_a3 ×9 errors**: SSRF refusal escaped
  `toolchain_provision` as raw NoMoralsError; facade now returns its
  {"error": ...} contract (refusal reported, never bypassed). Test
  class skips BY NAME with the provision error where apktool cannot
  provision (no java/cache, github.com private resolution); runs
  full where it can. Siblings a2/a4 same shape, same skip.
- **learn_webnav**: extractor stripped section context from steps and
  the implement hook ignored source titles, so sub-steps of a stated
  flow were honestly refused. Steps now carry heading context;
  mapping text includes source titles. rejected 5 -> 0.
- **training_plans**: date-dependent (Wed = rest). `control_train`
  gained injectable `day=`; test pins Monday.
- **registry dict_ok**: {"ok": False, "reason": ...} refusals lost
  their reason to "the tool reported failure"; Err now carries
  reason/text. (Found via ws4p4 dismiss.)
- **notifier stamp** (sibling, schedincident): `_insert_before_stamp`
  missed styled stamp forms; policy line landed after the stamp and
  delivery double-stamped. Forms added; test counts styled stamp == 1.

### Hermetic test fixes (equal/stronger)
- **gapfix_av_wiring ×5**: builtin EICAR-only rung honestly returns
  unknown; clean pins assumed clamscan. Fake clamscan on PATH (real
  exit-code contract) + NM_AV=clamav; engine pins updated.
- **wisdom_read_buttons ×4**: ⚪ tone markers are rejected (color =
  platform style, test_buttons_all_colors); labels repinned without.
- **mask_provision + ws4p4** (owner-grant class): explicit owner
  grant in harness (wave-26 craftfonts pattern); bare system call
  pinned denied fs.read. ws4p4 dismiss refusal pinned as typed Err
  with reason.
- **agents_morning_briefing**: already_scheduled False + scheduled +
  status created pinned; list_jobs failure now records (supersession
  cf. site 731) — exactly one named record asserted.
- **gapfix_auditL1**: proactive import lives in
  `_generate_and_persist_inner` since the wrapper split; pin follows.
- **schedincident sibling**: "timed out after 1s silent in" wording.

## Campaign slice

Fresh campaign on the snapshot (resuming wave-27's would plan-mismatch;
the tree changed): `scripts/suite_shards.py --root <snapshot> --out
~/workspace/suite-runs-w28/campaign --shards 4 --parallel 2
--chunk-files 25 --chunk-timeout 800 --deadline-seconds 600`,
artifacts `~/workspace/suite-runs-w28/campaign/`.

**5/112 chunks, 116/2,799 files, executed 2,925, passed 2,280,
failed 32, errors 0, skipped 613, wall 742 s, exit INCOMPLETE.**
Resume: same command with `--resume` against the snapshot (or a fresh
snapshot of the integrated wave-28 tree — plan will mismatch once
fixes land, as in waves 23–27).

## Queue: 32 failed, classified, not edited

- **parity13_status_depth ×10** — status family answers now route to
  the private lane (pointer/refusal in room) where tests pin the
  in-room answer text. Private-lane/audience class.
- **core_config_failures ×3** — watcher thread/lambda signature drift.
- **gapfix_braindispatch4 ×4** — pulse script morning/evening +
  degraded marking; motivation digest None.
- **gapfix_av_archive ×3** — same hermetic-scanner class as
  av_wiring (clean members read `unknown` without clamscan); the
  fake-clamscan harness from av_wiring is the known remedy shape.
- **reachability_ws2 ×3** — commitments styled heading pin; backup
  status/verify now background-job replies.
- **statusfix ×2** — verdict text `on · unproven` vs pinned `✓ live`.
- **Singles ×7** — i18n membership reply, play_registry_wiring stamp
  in send text, ws4p3_explore_autonomy (owner-grant class: system
  lacks net.out), d17p4_proxy_surface catalogue pin,
  dump3_skills_markup `&lt;name&gt;` escaping, games_gifting coin
  text, gapfix_netleak fake register lacks result_protocol kwarg.

No assertion weakened, nothing quarantined. Until a campaign lands
complete with executed == collected and zero failures/errors:
**not green, not claimed green.**

## Files changed (builder D)
Product: nomorals/agents/partner/runtime.py (ledger hunk),
nomorals/agents/scheduler.py, nomorals/agents/notifier.py,
nomorals/agents/apkforge/forge.py, nomorals/browser/learn.py,
nomorals/core/lanes.py, nomorals/health/training.py,
nomorals/learning/extract.py, nomorals/tools/registry.py.
Tests: 14 queue files + test_apkforge_a2/a4 + test_schedincident_fixes.
Docs: this file + docs/SUITE_RUNTIME.md wave-28 section.
No commit/push (integrator). social/chat/control.py untouched.
