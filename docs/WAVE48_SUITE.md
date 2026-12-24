# Wave 48 — Suite campaign: resume + queue root fixes

Base `3c7df2f3` (wave 47). Snapshot refreshed from git HEAD
(`git archive HEAD` over `~/workspace/suite-runs-w38/snapshot`,
isolated from concurrent builders), then `--resume`, deadline
600s, parallel 2, chunk timeout 600s, isolated sandbox venv.
**VERDICT INCOMPLETE — NOT GREEN: 59/156 chunks, 859/2,279
files, 17,863 executed, 17,389 passed, 299 failed, 15 errors,
160 skipped, 902s wall** (was 54/156, 788 files, 16,365
executed, 240 failed). Full-suite green remains owed and is
not claimed. New chunks: shard2-chunk008 (43 failures),
shard2-chunk009 (2), shard0-chunk020 (5), shard2-chunk010
(5), shard2-chunk011 (4); shard0-chunk021 **timed out** at
600s with 0 executed recorded — it bisects on next resume,
its slow root is not yet named. 614 test files added since
campaign start are not in the frozen plan; next campaign.

## Queue classes root-fixed (not quarantined)

New-queue failures (59) all addressed; every one reproduced
isolated first, queue files whole re-run green isolated
(below). Three further failures were unmasked behind the
capability class and root-fixed in the same pass.

- **Bare-registry capability denial** (secprobe 41,
  songrecon 3): the rigs called a deny-closed bare registry
  with no grant. Rigs now grant exactly the declared
  capabilities (`db.read`/`db.write`/`net.out` secprobe,
  `model.call` songrecon) — the deny-closed default is the
  product law, unchanged.
- **Domain verdict collapsed to Err** (unmasked: ban_report
  1, songrecon miss/unknown-action 2, product): both tools'
  `ok` is domain data (per-platform report verdict;
  hit/miss with stage/text/receipt), so under the default
  dict_ok protocol a miss lost its receipt. Both now declare
  `result_protocol="raw"`, the finance_send/audit_verify
  precedent.
- **/arena blanket-public** (public_bot_gating 1, product,
  security): `arena` sat in PUBLIC_COMMANDS, so strangers
  could reach the preserved content-arena verbs
  (approve/ship/apply/export/run) and bare /arena's status
  page. `command_scope` now judges /arena by verb:
  living-world + PvP (challenge/raid/accept) public,
  preserved/bare/unknown-topic personal. `arena` leaves
  PUBLIC_COMMANDS (census 496 → 495); living primaries
  `arena_*` stay public, owner runs every form.
- **ACP batch principal downgrade** (api_mcp 1, product):
  batch members run on lane threads where the request
  thread-local principal reads None, silently downgrading
  the owner to the bounded default (`shellish` vanished
  from devon/tools). The ACP endpoint now passes the
  in-flight principal explicitly, as the MCP mount already
  did.
- **Kill settled as failure** (boot_resume 1, product):
  the parallel step batch (and the timed agent thread)
  converted KeyboardInterrupt/SystemExit into a FAILED
  step, burning a mission a kill leaves RUNNING for boot
  resume. Process-death signals now re-raise in both.
- **Second autonomy stack** (infra aa35 1, product):
  `nm why` built a fresh handler-less stack instead of
  reusing `context.extras["autonomy_stack"]` like sibling
  surfaces, so it refused missions the live stack could
  run. It reuses the live stack when present.
- **Settings-less doctor context** (cmdline_doctor 1,
  product): `_env_update_home` dereferenced
  `context.settings` directly; a bare context crashed the
  setup wizard after writing was due. Now getattr-chained,
  NM_HOME fallback as documented.
- **Sanctioned-behaviour pins** (research cap 1, infra
  aa28/aa34 2, games_g1 1): explicit
  `NM_RESEARCH_LOOP_MAX_PROPOSALS=0` is unlimited (slice
  27), not clamped to 1; a principal duplicating the owner
  token/name is refused (wave-22 hardening) so the rig
  uses a distinct desk principal; `embed()` never raises
  (H-15) so consent denial is `[]` + typed `embed_safe`
  error; no-runtime CoreMind fail-closes DM ownership, so
  the rig passes the test-only `allow_no_runtime_dm`.
- **Catalog pins moved** (wave33 1, house_winner 3,
  surface_gating 1): arena catalog is 132 everywhere
  (61 core + 58 department + 13 life; all five surfaces
  agree), pins 114 → 132; the house winner name renders
  in decorative script, so the pin NFKC-folds before
  matching `👑 The House`; the public-catalog exclusion
  check matches entry form `<code>/status</code>`, not a
  substring a public one-liner legitimately contains
  ("renew/status").
- **Optional-extra honesty** (lookup_deepdig2 1):
  `phonenumbers` is the optional `osint` extra, absent
  from the sandbox venv; the MTN test now named-skips
  there, the sibling still pins the missing-lib skip
  behaviour. No carrier data is invented.

## Tests

`tests/test_wave48_suite.py` — arena verb scope both sides,
songrecon raw verdict, why live-stack reuse, doctor
settings-less context. Queue + neighbour files whole,
isolated (env -i, sandbox venv, workspace TMPDIR):
secprobe + wave48 59 passed; songrecon whole green in the
stale-numbers batch; public_bot_gating + public_menu 19
passed; research/games_g1/wave33/lookup/surface/house
batch 113 passed, 1 skipped (phonenumbers) with the one
public-gating failure then root-fixed above and re-run
green; boot_resume_failures + infra_organs + doctor +
api_mcp 64 passed. `test_stale_numbers` is red on the
shared tree (59,036 derived vs 58,976 documented —
concurrent builders' files included, README census is the
integrator's at merge, as in prior waves).

## Owed (named, not claimed)

97 chunks remain in the frozen record, including
shard0-chunk021's unnamed 600s timeout (bisects next
resume); the recorded 299-failure + 15-error queue beyond
the classes above (most earlier classes root-fixed in
waves 41–48, recorded until their chunks re-run); next
campaign must include the 614 post-plan test files;
full-suite green. Nothing here is green at suite scale
and nothing is claimed green.
