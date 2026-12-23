# Wave-26 — suite campaign slice + queue root-fix (builder E, 2026-12-23)

Status: **NOT GREEN — campaign INCOMPLETE.** Base `18d34300` (wave 25).
Other builders edited the main tree in parallel, so the campaign ran on
a snapshot copy (`~/workspace/suite-runs-w26/snapshot`, rsync excluding
`.git`, taken while the tree was clean); fixes landed in the main tree
only in disjoint files (no social/chat control, richmsg, wa_routes,
platform_parity). Isolated env throughout (venv
`~/workspace/nomorals-sandbox/venv`, `-o addopts=`).

## Wave-25 queue: done

All 10 wave-24-queue files + `test_parity10_viewonce_videonote` +
learning files, on the snapshot: **173 passed, 19 skipped, 0 failed**.
That includes parity10's 7 neighbor failures and both integrator items
(CLI census 254, ARCHITECTURE layer diagram) — the wave-25 integrator
closed them; nothing from wave 25 remains open.

## LearningAttachment.flush — real bug, root-fixed

Probe at base: 20 outcomes queued behind a slow store, `detach()` →
**1 of 20 landed**, `flush()` after detach spun its full timeout and
returned False. The worker exited on the stop flag without draining,
so detach and interpreter shutdown silently dropped the backlog —
exactly the rows learning exists to record.

Fix (`nomorals/llm/learning.py`): drain-on-stop worker (exit only when
the queue is empty), a gate serializing `note()` against the stop
signal (queued-before-stop drains, after-stop is refused, never
stranded), `flush()` fast-fails when the writer is dead with a backlog
or called from the writer itself, atexit uses the gated stop. Probe
after: **20 of 20 land**, flush returns True immediately. Three
regression tests in `tests/test_learning_serving.py`; learning files
18 passed.

## Campaign slice

Fresh campaign on the snapshot (resuming wave-24's would plan-mismatch;
the tree changed): `scripts/suite_shards.py --shards 4 --parallel 2
--chunk-files 25 --chunk-timeout 800 --deadline-seconds 700`, artifacts
`~/workspace/suite-runs-w26/campaign/`.

**5/112 chunks, 116/2,790 files, executed 2,892, passed 2,255,
failed 24, errors 0, skipped 613, wall 910 s, exit INCOMPLETE.**
Resume: same command with `--resume` against the snapshot (or a fresh
snapshot of the integrated wave-26 tree — plan will mismatch once
fixes land, as in waves 23–25).

## Queue: 21 of 24 root-fixed, 3 queued

All 22 non-chat failures reproduced standalone first. Fixed:

- **missions_pass54 ×3 + p9 siblings ×2** (product) — parallel level
  batch was bounded by iteration slots, not `max_parallel`, so a whole
  level executed before any settle: external pause/cancel, fail-fast
  and approval checks between waves never fired. Waves are now
  `max_parallel`-sized. The three sequential-semantics tests pin
  `max_parallel: 1` (default 2 is the deliberate M-15 contract; p9's
  `test_default_is_sequential` repinned to bounded-parallel). Sibling
  find: H-7's 300 s default step timeout shadowed mission-metadata
  `step_timeout_s` entirely — precedence is now explicit step >
  metadata > default, explicit 0 stays opt-out.
- **books_library_standalone ×1** (product) — PDF parser recovered
  pages by splitting joined text on blank lines, counting the
  `[truncated: …]` cap marker (and in-page paragraph breaks) as pages:
  cap 1 reported 2 pages. Parser now uses `read_pdf_page_texts`; the
  marker becomes `pdf_total_pages` metadata.
- **mongo_p5 ×1** — wave-25's six department stores (audiosticker,
  birthdays, richmsg ledger, sticker sequences, stickers, themes)
  classified `residue` in `storage/sidecars.py` with their real tables.
- **gapfix_craftfonts ×6** — tool harness now passes the explicit
  owner grant (bare call denied `fs.write`, value None); attribution
  hash check skips by name when the craft-fonts clone is absent under
  isolated HOME, runs full where present.
- **wave_burndown purge ×4** — explicit owner grant + confirmation
  token against a real policy on the registry context; public-surface
  refusal repinned to the registry-level Err naming owner-only.
- **caps_slice34 executor ×1** — bounded pools ride
  `FarmThreadPoolExecutor` (wave-15), pinned with its `max_workers`.
- **consolidation ×1** — handler call now carries actor/context;
  pin asserts action + `scheduler:memory-consolidation` actor.
- **universal_llm_wiring ×1** — H-15 contract: `embed` never raises,
  returns `[]` + typed `last_embed_error`; `embed_safe` reason pinned.
- **scheduler_pass11 ×1** — `ensure_job` updates spec in place
  (id/history preserved, `changed == ["spec"]`); repinned.
- **gapfix_core_libraries ×2** — `core/clock.py` (injectable clock,
  live importers) and `social/chat/output_style.py` are legitimately
  back; guard now pins the two modules that stayed deleted plus the
  `core.output_style` spelling.

Queued, not edited:

- **caps_slice34 registry totals ×1** — live 1,021 vs census pin 1,019
  (`tests/caps_census.py`). Census territory; wave-26 builders may
  still add caps — integrator re-pins once.
- **image_audience_tails ×2** — `social/chat/makers` surface, owned by
  another builder this wave (`MakerError: that file isn't an image…`
  + audience flag). Root named, fix is that owner's.

Verification (main tree, isolated env): fixed clusters + siblings
101 passed / 1 skipped in the combined run, then the last 3
(burndown purge, craftfonts) 33 passed / 1 skipped; missions p9
timeout/parallel + pass54 21 passed; books standalone + mongo_p5
inside the 63-passed sibling run. No assertion weakened, nothing
quarantined. Until a campaign lands complete with executed ==
collected and zero failures/errors: **not green, not claimed green.**

## Files changed (builder E)

Product: `nomorals/llm/learning.py`, `nomorals/missions/runner.py`,
`nomorals/documents/parsers.py`, `nomorals/storage/sidecars.py`.
Tests: `test_learning_serving.py`, `test_missions_pass54.py`,
`test_missions_p9.py`, `test_caps_slice34.py`, `test_wave_burndown.py`,
`test_gapfix_craftfonts.py`, `test_gapfix_core_libraries.py`,
`test_consolidation_single_registration.py`,
`test_universal_llm_wiring.py`, `test_scheduler_pass11.py`.
Docs: this file + `docs/SUITE_RUNTIME.md` wave-26 section.
No census/count docs edited, no commit/push (integrator).
