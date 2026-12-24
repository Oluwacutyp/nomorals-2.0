# Wave 40 — Suite campaign: timeout bisected and root-fixed

Base `b85541fc`. Campaign resumed on a snapshot refreshed
to the wave-40 tree (same plan/files), `--resume`,
deadline 660s, parallel 3, chunk timeout 600s.
**VERDICT INCOMPLETE: 26/156 chunks, 374/2,279 files,
7,750 executed, 7,597 passed, 124 failed, 0 errors,
29 skipped, 1,151s wall** (was 20/156, 288 files,
5,960 executed, 97 failed). Full-suite green still owed;
next resume bisects `shard0-chunk008` (new timeout, 3 dots
in 600s under parallel contention — first files
`test_chat_jobs_slice37`, `test_d1921m7_maps_agent`,
`test_d24sr2_songrecon_bench` — isolated bisect: chat_jobs 17 passed/7s, maps_agent 28 passed/45s, songrecon_bench >90s at 8 dots, the likely root).

## The shard2-chunk006 timeout, bisected

All 15 files run isolated (scrubbed env, 150s cap). Eight
failures seen before the hang accounted exactly:
browser_engines 1, progression_unlocks 4, status_format 3.
`test_status_format.py` was the hang: 40/59 tests at the
150s cap, CPU-spinning; `test_wave16_legacy_retirement.py`
took 73s alone. Faulthandler dumps truncated at 100
threads — leaked DB/progress/live-edit threads hid the
main stack in both logs.

## Root fixes (not quarantine)

- **Progression**: achievements grant
  `unlock:capability:research.advanced`, unknown to policy.
  `Capability.RESEARCH_ADVANCED` registered + progression-
  grantable; `fs.*`/`exec.*`/`db.admin` still never.
- **Browser engines**: test assumed Playwright Chromium on
  the box. It now asserts the honest refusal names the
  absence when unavailable; builtin refusals still pinned.
- **Status format**: verdict census for 4 new producer
  modules; refusal frames pin per-surface `surface_header`
  (design law), not the old double-struck `header()`;
  `/py` (refusal frame), `/mission list`, `/task list`,
  `/workflow list` moved single-line → framed (brain note
  made them multi-line framed reports); 4 novel long-send
  sites `cannot-wear` like their siblings. Producer scan
  bytes-prefilters `Card(` before decoding.
- **Wave16 census**: bytes/regex prefilter — AST-parse only
  files whose import names `scheduler` (73s → seconds).
- **Brain-gate classification** (the speed root): consult
  path reclassified handlers cold per dispatch. Now
  `_classify_handler_cached` (copy-on-return) plus a
  **disk cache** `$NM_HOME/cache/brain_gate_handlers_v1.json`
  keyed (module, qualname, source sha256) for the rules
  1–2 base verdict; rule 3 rechecked live against the
  registry, so registry changes never hide. 28 surface
  dispatches: 47s cold → 3.1s warm process.
- **Code graph**: difflib length + `quick_ratio` prefilters
  (exact-preserving) over ~36k names; stat fast path
  (mtime_ns+size) skips read+sha, sha-same skips parse.
  Blind spot named: content change preserving both.

Result in campaign: `shard2-chunk006` **passed via bisect,
289 passed / 1 skipped**; `test_status_format.py` green
full-file (59 passed, 57 subtests, ~60s warm).

## Tests

`tests/test_wave40_suite.py` — research.advanced grantable
while fs.write stays denied, classify cache returns
copies, code-graph search/build fast path.

## Queue (named)

124 failures across completed chunks (97 prior + 27 new:
shard0-007 6, shard1-007 2, shard1-008 7, shard1-009 9,
shard2-007 3) — incl. cmdsilence failover, materialcraft
attribution/tool, slice7 error ledgers, gapfix trade/gstatus
class. `shard0-chunk008` timeout bisects next resume.
130 chunks remain. Nothing here is green and nothing is
claimed green.
