# Wave 49 — Suite campaign: resume + queue root fixes

Base `ed96063b` (wave 48). Snapshot isolated from concurrent
builders (`git archive HEAD` to `~/workspace/suite-runs-w49/
snapshot`), frozen-plan campaign resumed in place
(`~/workspace/suite-runs-w38/campaign`), `--shards 6
--parallel 2 --chunk-files 15 --chunk-timeout 600
--deadline-seconds 600 --resume`, sandbox venv.
**VERDICT INCOMPLETE — NOT GREEN: 62/156 chunks, 903/2,279
files, 18,941 executed, 18,438 passed, 319 failed, 15 errors,
169 skipped, 874s wall** (was 59/156, 859 files, 17,863
executed, 299 failed). Full-suite green remains owed and is
not claimed. New chunks: shard2-chunk012 (10 failures),
shard2-chunk013 (3), shard2-chunk014 (5); shard0-chunk021
bisected as promised — b0 landed (148 executed, 2 failed),
b1 timed out again and split: b1.b0 (gapfix_calib_loop,
infrastructure, personal_bot, voice_godtier) timed out at
337s, b1.b1 not-run at the deadline. The slow root is now
named: `test_infrastructure.py` is a meta-suite that ran 25
suites serially in subprocesses. 618 test files added since
campaign start are not in the frozen plan; next campaign.

## Queue classes root-fixed (not quarantined)

New-queue failures (20) all addressed; every one reproduced
isolated first (hf_cache only under the shard env, below),
queue files whole re-run green isolated (below).

- **Bare-registry capability denial** (crafti18n 8,
  openculture 1): rigs called a deny-closed bare registry
  with no grant. Rigs now grant exactly the declared
  capability (`fs.read` craftlibs, `net.out` free_learning)
  and assert the outcome — the deny-closed default is the
  product law, unchanged (wave-48 precedent).
- **Attribution clone-absent honesty** (crafti18n 1): the
  runner's contract reports an absent upstream clone as
  named skips, never silently passed; the pin demanded
  `skipped == []` / `verified > 100`, impossible under an
  isolated HOME. Pin now: no failures, every skip names the
  missing clone, verified + skipped > 100.
- **Reading pager dropped on the userbot** (novel 2,
  product): `_reading_pager_ok` gated on
  `supports_buttons`, but native keyboards are not required
  (buttons everywhere; `output_router.transport_caps` is the
  same rule) — the Telegram userbot renders authored buttons
  as tappable lines, so gating dropped the pager's verbs
  there. Gate is now in-place text edit + never WhatsApp.
  `RuntimeSearchMixin` also gains its own `_ref_from_key`
  (identical construction) so the mixin stands alone instead
  of AttributeError-ing outside the full runtime.
- **Lazy-import inventory drift** (lazy_constants_guard 1):
  department PEP 562 surfaces and cmdline lazy commands
  spread since the last pin (1,176 served names, 35 modules;
  scheduler's CronJob/EventHook/Reminder/ScheduledTask/
  Scheduler are eager now and left the pin; 3 device_takeover
  class fallbacks pinned). Re-measured live, re-pinned, per
  the guard's own design.
- **HF cache XDG leg** (models_provision 2): the fixture
  cleared HF_HOME/HF_HUB_CACHE but not XDG_CACHE_HOME, which
  is part of HF's own resolution and which the suite runner
  sets per shard — the default legitimately landed under
  the XDG cache. Fixture clears it; product mirror unchanged.
- **Decorative-script pins** (presentation_overhaul 3): doc
  footers carry `STAMP_TEXT_STYLED` (NFKC fold is the plain
  stamp); the music delivery is the decorative card, which
  preserves the semantics (canonical recording unlabeled,
  nightcore win labeled + "original recording wasn't
  obtainable"). Pins NFKC-fold before matching content.
- **ensure_job seam contract** (agents_modes 2): pins
  predated the canonical upsert seam — status dict
  (`created`/`updated`, `remove_failed` reported, never
  vetoing), and a `list_jobs` failure reads as "no existing
  job" so registration still lands. A truly dead scheduler
  still returns None; that leg is pinned too.
- **Infrastructure meta-suite serial** (timeout leaf):
  25 independent subprocess suites now run concurrently
  (bounded workers, `NM_INFRA_SUITE_WORKERS`, failure report
  in SUITES order), each with its own HOME/NM_HOME/TMPDIR —
  parallel suites sharing one NM_HOME contend on the same
  databases — and a suite timeout is a named failure, not a
  crash hiding the rest. Honest limit: verified isolated,
  the meta-suite still runs 571–867s and
  `test_partner_runtime.py` alone exceeds its 600s subprocess
  budget under contention, so the leaf will time out by name
  on next resume until that suite's own cost is cut; not
  claimed fixed.

## Tests

`tests/test_wave49_suite.py` — pager gate both sides,
standalone mixin `_ref_from_key`. Queue + neighbour files
whole, isolated (env -i, sandbox venv, workspace TMPDIR,
shard-shaped XDG): wave49 + openculture + novel + hf_cache
+ presentation + agents_modes 72 passed; crafti18n whole
green in the crafti18n+lazy batch (69 passed, the one lazy
failure being a re-pin script misplacement, fixed and
re-run: lazy_constants_guard 4 passed).

## Owed (named, not claimed)

94 chunks remain in the frozen record, including
shard0-chunk021.b1.b1 not-run and the b1.b0 leaf's unmasked
failures found isolated but not yet in the recorded queue:
gapfix_calib_loop uncertainty pin (0.398 vs >0.5),
voice_godtier fish freeform `[curious]` tag, and
personal_bot `test_doc_matches_generator` (arena help text
drift — arena wiring is a concurrent builder's surface this
wave, skipped by name). The recorded 319-failure + 15-error
queue beyond the classes above (most earlier classes
root-fixed in waves 41–49, recorded until their chunks
re-run); next campaign must include the 618 post-plan test
files; full-suite green. Nothing here is green at suite
scale and nothing is claimed green.
