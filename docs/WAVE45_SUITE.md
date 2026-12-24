# Wave 45 — Suite campaign: resume + queue root fixes

Base `07b10bf8` (wave 44). Campaign resumed on a snapshot
refreshed from git HEAD (isolated from concurrent builders),
`--resume`, deadline 600s, parallel 2, chunk timeout 600s.
**VERDICT INCOMPLETE: 45/156 chunks, 655/2,279 files,
13,535 executed, 13,197 passed, 210 failed, 15 errors,
113 skipped, 613s wall** (was 41/156, 597 files, 12,522
executed, 204 failed). Full-suite green remains owed and
is not claimed. New chunks: shard1-chunk015 **passed**
(285 passed, 1 skipped — the wave-44 OOM root fix proven
inside the campaign, not only isolated), shard1-chunk016/
017/018 (3+4+2 failures, all root-fixed below),
shard0-chunk018 **timeout** with 341 passed / 0 failed:
`tests/test_braindispatch_census.py` alone ate 504s
(two census-reproduction tests at ~232s each on a cold
derivation cache); it bisects on next resume and the
slow-file ledger names it. 594 test files added since
campaign start are not in the frozen plan; they belong
to the next campaign.

## Queue classes root-fixed (not quarantined)

New-queue failures (9) all addressed, each re-run green
isolated (batch: 18 passed, 1 named skip):

- **Listing grammar** (tool_listing 1): `_format_params`
  rendered hijack_guard's tuple-repr defaults
  (`"('write',)"`) inline; the parens closed the listing's
  own `(...):` grammar and minted a phantom `)"`
  parameter. Defaults whose repr carries parens now render
  bare, same law as the existing `", "` separator rule.
- **Swallowed exception** (directed E103 1): Kaggle cache
  summary parse `except ValueError: pass` now falls back
  to the named default backend explicitly.
- **Attribution hashes** (vits 1): `moji/model_def.py`,
  `train.py`, `bertfe.py` were edited in wave 21 without
  re-measuring `vits-attribution.toml` sha256; values
  re-measured, upstream hashes unchanged, header notes it.
- **Optional extra** (step9_bots 1): encrypted-backup
  roundtrip needs the `cryptography` chat extra; named
  skip when absent (session-backup precedent), full
  roundtrip where present.
- **Live payload vocabulary** (evening_pulse 2): the live
  registrar writes `scope: "owner"` and the slot timezone;
  tests pin that payload, and the already-scheduled
  control job now carries matching timezone+payload —
  without them `ensure_job` rightly reconciles instead of
  reporting already-scheduled.
- **Clone-absent attribution** (finetrainers 1): under an
  isolated HOME the upstream clone is absent and every
  upstream entry honestly skips by name; the test now
  asserts exactly that (failed == [], skipped == upstream
  count, devon entries verified) and the full 39-hash
  check where the clone exists.
- **Reachability is environment state** (publicface 1):
  "live at /p/…" depends on a running `nm serve`; the
  probe is pinned reachable in the publish test, the
  NOT-reachable honesty path stays pinned elsewhere.
- **Wall-clock premise** (commandbuttons 1): a 0.5s
  progress delay legitimately fires mid-command under
  campaign load. The fast-command test is now
  deterministic: 30s delay, capture the armed timer,
  send, fire it late by hand, assert no zombie ⏳.

## Tests

`tests/test_wave45_suite.py` — paren-default listing
render, corrupt Kaggle cache summary fallback. Queue
batch re-run green isolated (env -i, sandbox venv):
wave45 + vits attribution + step9 crypto skip +
tool_listing + evening_pulse file + finetrainers
attribution + publicface approve + commandbuttons fast
+ directed error scan (18 passed, 1 skipped);
tool_listing + publicface files whole (17 passed with
wave45).

## Owed (named, not claimed)

111 chunks remain in the frozen record; shard0-chunk018
must bisect/complete on resume (braindispatch census
cold-cache cost is the named slow file — derivation
cache warmth under isolated NM_HOME is the root to
attack, not a timeout raise); the recorded 210-failure +
15-error queue beyond the classes above (most earlier
classes were root-fixed in waves 41–45 and stay recorded
until their chunks re-run); next campaign must include
the 594 post-plan test files; full-suite green. Census
numbers in `docs/SUITE_RUNTIME.md`/`README.md` are the
integrator's regen once concurrent wave-45 builders
settle. Nothing here is green at suite scale and nothing
is claimed green.
