# Wave-27 — suite queue root-fix + campaign slice (builder C, 2026-12-23)

Status: **NOT GREEN — campaign INCOMPLETE.** Base `cbb6ab22` (wave 26).
Other builders edited the main tree in parallel (arena/home/transport),
so the campaign ran on a snapshot (`~/workspace/suite-runs-w27/snapshot`
= `git archive HEAD` + this builder's 7 suite-fix files copied over);
fixes landed in the main tree only in disjoint files. Isolated env
throughout (venv `~/workspace/nomorals-sandbox/venv`, `-o addopts=`,
isolated HOME).

## Wave-26 queue: 3/3 root-fixed

All three reproduced standalone first (3 failed, 44 passed across
`test_caps_slice34` + `test_image_audience_tails`).

- **caps_slice34 registry totals ×1** — live 1,021 vs census pin 1,019.
  Accounting, measured live: social 61 → 63, unlimited 266 and
  protective 284 unchanged. The +2 landed wave 17 with the
  pending-input prompt store (`social/chat/control.py`):
  `NM_SOCIAL_CONTROL_PENDING_INPUT_TTL_S` (300) and
  `NM_SOCIAL_CONTROL_PENDING_INPUT_MAX` (1024), finite non-protective
  defaults. Re-pinned in `tests/caps_census.py` with that accounting;
  all 18 `registry_totals` tests across the caps slices pass. If a
  parallel wave-27 lane adds caps, the integrator re-pins once more
  from the live measurement.
- **image_audience_tails ×2** — one root: `remove_background_bytes`
  hands `load_image` a `BytesIO` of downloaded photo bytes, and
  `load_image` (`nomorals/media_edit/images.py`) called
  `Path(BytesIO)`, raising TypeError that removebg surfaced as "that
  file isn't an image I can open" for every photo. Root fix in the
  loader, not the caller: `load_image` now accepts a path, raw
  bytes/bytearray/memoryview, or a binary stream (Pillow opens all
  three), with the owner-set `NM_MEDIA_EDIT_MAX_IMAGE_BYTES` cap
  binding bytes and streams exactly as files (seekable measured
  without consuming, non-seekable read once), and a typed
  `MediaEditError` for anything else. Regression test
  `test_load_image_accepts_bytes_and_streams` in
  `tests/test_media_edit_standalone.py`.

Verification: caps_slice34 + image_audience_tails +
media_edit_standalone **64 passed**.

## Sibling find: 5 pre-existing caps-slice failures, root-fixed

Running every `tests/test_caps_slice*.py` on the snapshot (the census
re-pin touches 18 files) surfaced 5 failures the wave-26 campaign
never reached: **604 passed, 5 failed**. All five root-fixed:

- **caps_slice21 ×2** — wave 16's two context caps
  (`NM_CONTEXT_BUDGET_TOKENS`, `NM_CONTEXT_WORKERS`) were registered
  without `_ENV_MAP` entries, so `/core env` classified them ignored,
  and the table pin still said 11. Added both entries
  (`direct:nomorals/context/department.py`, where they are read) in
  `nomorals/core/config.py`; pin 11 → 13 with the accounting.
- **caps_slice29 ×1** — the deleted-dead-constant word guard tripped
  on `_MAX_LABEL`, a live wave-17 button-label bound in
  `social/chat/content_buttons.py` that collides with the deleted
  `studio.panel._MAX_LABEL`. Renamed the live constant to
  `_MAX_BUTTON_LABEL` (distinct name, same behavior); the guard's
  intent — the deleted studio name stays gone — is untouched.
- **caps_slice32 ×2** — museum became a package; `_ZIP_MAX_FILES` /
  `_ZIP_MAX_BYTES` now live in `nomorals/museum/core.py`, where the
  zip/unzip lookups happen. Tests monkeypatch `nomorals.museum.core`
  instead of the package; assertions unchanged.

Verification: the 5 tests **5 passed** on the main tree.

## Campaign slice

Fresh campaign on the snapshot (resuming wave-26's would plan-mismatch;
the tree changed): `scripts/suite_shards.py --root <snapshot> --out
~/workspace/suite-runs-w27/campaign --shards 4 --parallel 2
--chunk-files 25 --chunk-timeout 800 --deadline-seconds 600`,
artifacts `~/workspace/suite-runs-w27/campaign/`.

**6/112 chunks, 141/2,796 files, executed 3,412, passed 2,748,
failed 26, errors 9, skipped 629, wall 842 s, exit INCOMPLETE.**
Resume: same command with `--resume` against the snapshot (or a fresh
snapshot of the integrated wave-27 tree — plan will mismatch once
fixes land, as in waves 23–26).

## Queue: 35 (26 failed + 9 errors), classified, not edited

The four largest clusters were reproduced standalone on the snapshot
(av_wiring + wisdom + telegram gate + morning briefing: 15 failed,
40 passed) — real failures, not chunk interference. By file:

- **apkforge_a3 ×9 errors** — setup SSRF-blocks `github.com`
  resolving to a private address (198.18.173.155) in this env;
  env/network honesty, same class as wave-24's apkforge_a1.
- **gapfix_av_wiring ×5** — verdict `unknown` vs expected `clean`:
  no clamscan on this box, so `unknown` is the honest answer; the
  tests are not hermetic about scanner presence.
- **telegram_bot_public_gate ×5** — owner/stranger `/model`,
  `/upgrade`, `/start` now reach `handle_control` on the public bot
  instead of being blocked at the gate; unknown slash no longer
  falls through to chat. Social/chat control territory.
- **wisdom_read_buttons ×4** — button labels gained a `⚪ ` prefix;
  test pins predate it. Repin or product call, owner's.
- **gapfix_owner_priority ×3** — owner/group lane thread names no
  longer start with `nm-group`. Social/chat territory.
- **Singles ×9** — agents_morning_briefing (`already_scheduled:
  False` now present, test pins absence), dbstal_fix (None `.get`
  in timeout histogram), double_send_apps (group apps answer twice),
  gapfix_auditL1 (proactive import list pin), learn_webnav (5 ≠ 0
  learned recipes), mask_provision + ws4p4_niche_discovery (actor
  `system` lacks `fs.read` — owner-grant contract class, cf.
  wave-26 craftfonts/burndown), training_plans (date-dependent
  readiness text), wave3_adoption (OWNER-PRIVATE-MEMORY present in a
  telegram-bot DM snapshot — leakage-shaped, look first).

No assertion weakened, nothing quarantined. Until a campaign lands
complete with executed == collected and zero failures/errors:
**not green, not claimed green.**

## Files changed (builder C)

Product: `nomorals/media_edit/images.py`, `nomorals/core/config.py`,
`nomorals/social/chat/content_buttons.py`.
Tests: `tests/caps_census.py`, `tests/test_media_edit_standalone.py`,
`tests/test_caps_slice21.py`, `tests/test_caps_slice32.py`.
Docs: this file + `docs/SUITE_RUNTIME.md` wave-27 section.
No commit/push (integrator).
