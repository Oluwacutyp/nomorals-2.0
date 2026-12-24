# Wave 61 — suite queue-47 root-fixes + campaign slice (2026-12-24)

Status: **NOT GREEN — campaign INCOMPLETE.** Full-suite green remains
owed and is not claimed. The wave-60 queue of 47 is root-fixed in the
live tree; the campaign slice ran from a pre-fix HEAD snapshot in
parallel, so those fixes are NOT inside the frozen chunk record until
their chunks re-run. Drill-guard live wiring: `docs/WAVE61_DRILLS.md`.

## Campaign slice

Base `1cfa45fc` (wave 60), snapshot `git archive HEAD` to
`~/workspace/suite-runs-w61/snapshot` before concurrent builders'
edits, frozen campaign `~/workspace/suite-runs-w38/campaign` resumed
isolated (`env -i`, workspace HOME, `--shards 6 --parallel 2
--chunk-files 15 --chunk-timeout 600 --deadline-seconds 540 --resume`).

Result: exit 2 INCOMPLETE, **99/156 chunks, 1,443/2,279 files,
executed 30,417, passed 29,641, failed 544, errors 28, skipped 204,
wall 626 s** (was 96/156, 29,458 executed, 522 failed). Delta:
+3 chunks, +45 files, +959 executed, +929 passed, +22 failed,
+8 skipped. 57 chunks remain; shard0-chunk021 still `timeout` on the
`test_infrastructure.py` leaf (0 executed). Frozen plan excludes 654
post-plan test files (2,933 in snapshot vs 2,279 planned); next
campaign must include them. Census now 59,689 test functions /
2,934 test files; commands unchanged 1015 (566 public), parity
missing 0; dispatch chain 557→554 branches (maker dispatch unified).

## Wave-60 queue (47) — root-fixed, wrong side named per class

No quarantine, no suppression, no skip-as-fix.

- **maker_tools 5 (production):** imgedit/productshot/flyer unified
  into MAKER_COMMANDS/MEDIA_KINDS/MEDIA_DELIVERED_KINDS, one dispatch
  door (flyer gate kept); WA full menu binary-searches widest desc
  width fitting the real 65,536 cap (82,469→65,025, no commands
  dropped); pool-down pins assert honest self-render pair/copy, QR
  pin hermetic.
- **voice_note_routing 4 (pins):** declared `(parts, degraded, note)`
  shape unpacked; brain double gained `mood`.
- **gapfix_job_system 10 (fixture):** owner token re-registered as
  extra principal — the exact bug the duplicate-token guard refuses;
  guard right, fixture fixed.
- **case_godtier 1 (production):** duplicate SPY word "ocean" and 14
  duplicate trivia questions replaced; uniqueness pins added.
- **connectors_plaid_failures 1 (both):** vault `list_all` crash now
  honours documented honest-refusal contract; `_items` crash raises
  named ConnectorError, never fake "no banks".
- **gapfix_voice_composition 1 (production):** explicit longform
  sizing; chunked-contract callers opt into 600/1200 (audiobook,
  speak_long, books fallback), bare unlimited default unchanged.
- **ws3p3_platform_truth 1+1 (pin + production):** default platform
  set legitimately grew; LinkedIn explicit-None builder sentinel.
- **label_slice4 9 (probe treatment + production siblings):**
  provisioned box asserts real rung, bare box asserts honest fallback
  (no skip-as-pass); svs_dir param, forced-fluidsynth honest refusal,
  soundfont certifi-CA SSL retry, manifest honesty, tmp_path leaks.
- **groupdup_fix 4:** arbitration law pins (verified-absent claim
  race, defer), production HTML-escaping leak on WhatsApp gated on
  supports_html, WA keyboard family-nav pin.
- **fix17_weaknesses 2:** wisdom checker rejected every slug —
  now verifies pending-manifest re-read, fail-closed kept; archive.org
  transport-error honest skip + hermetic parse pin.
- **gapfix_fileopen 7 (production):** thread-local turn-extras
  snapshot with no active turn shadowed later readers; no-op without
  begin_turn, regression pin, chunk-order simulation passes.
- **d16p4 1 (pin):** "nothing is cut" preamble owner-removed
  2026-12-07; content-first pin.
- **personal_bot 1 (doc):** regenerated from generator.

Verification (isolated): subset A queue files 192 passed; subset B
label 29, groupdup 23, fix17 49+2 skipped, fileopen/d16/personal
61+1 skipped, adjacent 44+37; drills wave61+60 36 passed. Integrator
combined run recorded in wave-61 handoff. One pre-existing adjacent
failure left named: `test_whatsapp_group_help_framed_with_claim_block`
(group-help content, not menu renderer).

## New-failure queue (22, classified, not fixed)

- **gapfix_speedtest 12:** 6 loopback seed refused by SSRF guard
  (127.0.0.1), 6 FileNotFoundError under fastcom-verify tmp dirs.
- **phone_osint 4:** phonenumbers absent in campaign venv, carrier
  skipped vs expected found/MTN (optional-stack class).
- **routing_g1 3:** `_RuntimeStub` missing `_record_command_outcome`.
- **no_meta_narration 1:** decorated music banner vs plain pin.
- **wave85_games 1:** registry grew guesssong past pinned 22.
- **games_mastery 1:** 2048 full board without 2048 reports winner.

## Owed

57 chunks remain (incl. shard0-chunk021 timeout leaf); recorded
544+28 totals carry pre-fix classes until chunks re-run; queue 22
above; next campaign includes 654 post-plan files; full-suite green;
live proof with Stephanie (drill idle tick + proof file on her host,
maker/WA menu, group-help claim block).
