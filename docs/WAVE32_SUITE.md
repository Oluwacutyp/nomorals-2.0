# Wave 32 — ws4p5 guard-poison root fix + campaign slice (builder A, 2026-12-23)

Status: **NOT GREEN — campaign INCOMPLETE.** Base `0c864881`
(wave 31). Parallel builders edited the main tree, so the campaign
ran on a snapshot (`~/workspace/suite-runs-w32/snapshot` =
`git archive 0c864881` + this builder's four files), isolated env
throughout (sandbox venv, `env -i`, isolated HOME/NM_HOME/TMPDIR).
No push, no real traffic (fake transports only) from this builder.

## ws4p5_download_artifacts ×3 — root-fixed

Reproduced standalone first: exactly the wave-31 queue —
`test_store_failure…`, `test_identical_redownload…`,
`test_same_bytes…` all refused at the guard ("this link failed
recently (site_error) — not re-fetched") for the shared fixture
URL `https://cdn.test/song.mp3`. Root: the file's
intentional-failure test records `site_error` in the durable
per-URL failure memory (`nomorals/media/download_failures.py`,
NM_HOME-resolved), and the file had no isolation fixture, so the
record outlived its test and poisoned every later download of
that URL in the process.

Two-layer fix, neither weakens an assertion, nothing quarantined:

1. **Fixture isolation (the sibling pattern).** ws4p5 now carries
   the autouse `_isolated_download_failure_home` fixture from
   `test_downloader.py` / `test_downloads_pass53.py`: per-test
   NM_HOME (sibling of tmp_path via `tmp_path_factory`, so
   download freshness scans never see the home's database files)
   + `clear_failures()` before/after.
2. **Product exoneration.** The memory had no way to forget: a
   landed download is newer evidence than a recorded failure, yet
   the record stood — an expired transient still counted toward
   repeat-transient escalation after an intervening success, and
   a record written against the resolved URL (the guard checks
   the URL as asked) or by another caller mid-flight condemned a
   link that had just served. New
   `download_failures.forget_url_failure(url)` drops that URL's
   download-scope records only (search-scope evidence and other
   URLs untouched, durable save, never raises);
   `MediaDownloader._succeed` (the single landed-download funnel)
   calls it for `report.url` and a differing `resolved_url`. The
   AV-infected early return deliberately does not exonerate.
   Pins (+2 tests in ws4p5): landed download exonerates (via the
   guard-exempt `local_error` record), forget scopes to one
   URL/download-scope and no-ops on unknown/empty.

Adjacent stale double found verifying (pre-existing at base,
reproduced on the clean snapshot): `test_downloader.py`
ToolWiringTests ×3 — the registry double's `register()` lacked
the real contract's kwargs (`action_capabilities`, wave-23
per-action narrowing), so registration TypeErrored before any
tool existed. Double now carries `**kw` (the wave-31 hang_fix
precedent); sibling sweep: every other `def register(name…`
double in tests already takes `**kw`.

Verification (isolated env): ws4p5 + wave31_cobalt **18 passed**;
then test_downloader + ws4p5 + wave31_cobalt +
downloads_pass53 **71 passed, 0 failed**.

## Campaign slice

`scripts/suite_shards.py --root ~/workspace/suite-runs-w32/snapshot
--python ~/workspace/nomorals-sandbox/venv/bin/python
--out ~/workspace/suite-runs-w32/campaign --shards 4 --parallel 2
--chunk-files 25 --chunk-timeout 800 --deadline-seconds 600`

**5/116 chunks, 111/2,820 files, executed 2,881, passed 2,299,
failed 52, errors 0, skipped 530, wall 699 s, exit 2 INCOMPLETE**
(deadline stopped new chunks; in-flight finished; sibling
builders shared the box). Per chunk (executed/passed/failed/
skipped): shard0-chunk000 499/475/1/23, shard1-chunk000
852/363/1/488, shard0-chunk001 517/489/28/0, shard1-chunk001
499/479/18/2, shard0-chunk002 514/493/4/17. ws4p5/downloader
files were not in the executed chunks; their proof is the
standalone verification above. Resume: same command with
`--resume` against the snapshot (or a fresh snapshot of the
integrated wave-32 tree — plan will mismatch once fixes land,
as in waves 23–31).

## Queue: 52 failed, classified by root/owner (not edited here)

- **Parity private-lane routing (21)** — parity17_commerce 16 +
  parity11_search 5: replies diverted to "answered in your
  private lane — check your DM" / private-lane-refused instead
  of the in-chat answer the pins expect. Same family as wave-28's
  parity13 private-lane queue; agents/partner owner.
- **Capability grants (10)** — pass98_ledger_tool 6
  (`actor 'test' lacks 'fs.read'`), pass90_web_search 2
  (`'system' lacks 'net.out'`), gapfix_pattern_study 1
  (`db.read`), gapfix_stableanimator 1 (`media.gen`): tool tests
  denied at the gate; owner-grant harness / per-action narrowing
  contract, tools/policy owner.
- **Novel sources pool (6)** — novel_sources_expand: expanded/
  verified pool reads empty (`[] != ['verifiedsrc']`, limit-none
  0 != 30); books/novel sources owner.
- **Presentation styled frames (4)** — presentation_phase3:
  status/catalog/help card frames and public-catalog owner-command
  exclusion drifted from pins; social/chat design owner.
- **Announcement-once cards (5)** — orphanfix_bridge_identity 3 +
  queued_defects_39 2: expected announcement card count 1–2, got
  0; bridge/provision owner.
- **Shopping FX cache (2)** — shopping_godtier FxHelperTests:
  cached value 1550 != 1400, fallback not cached; commerce owner.
- **WhatsApp cost (2)** — whatsapp_cost cart-recovery sender/
  budget counts; social/whatsapp owner.
- **Singles (2)** — wave12_godtier_organs standalone-script
  traceback in organs.py; wave8_autonomy_scheduler parallel
  dispatch 0.78 s vs 0.7 s bound under shared-box load (timing
  class, re-verify standalone before assigning).

## Files changed (suite slice)

Product: `nomorals/media/download_failures.py`
(`forget_url_failure`), `nomorals/media/downloader.py`
(exonerate on `_succeed`).
Tests: test_ws4p5_download_artifacts (isolation fixture + 2
pins), test_downloader (register double `**kw`).
Docs: this file + `docs/SUITE_RUNTIME.md` wave-32 section.
Integrator note: +2 test functions, no new test files from this
builder; counts need re-deriving after all wave-32 builders land.
No commit/push (integrator).
