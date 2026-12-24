# Wave 30 — suite campaign slice + queue root fixes (builder C, 2026-12-23)

Status: **NOT GREEN — campaign INCOMPLETE.** Base `09762e46`
(wave 29). Parallel builders edited the main tree (arena/control/
parity/wa_routes/runtime), so the campaign ran on a snapshot
(`~/workspace/suite-runs-w30/snapshot` = `git archive 09762e46`),
isolated env throughout (venv, `env -i`, isolated HOME). No push,
no real traffic from this builder.

## Campaign slice

`scripts/suite_shards.py --root ~/workspace/suite-runs-w30/snapshot
--out ~/workspace/suite-runs-w30/campaign --shards 4 --parallel 2
--chunk-files 25 --chunk-timeout 800 --deadline-seconds 600`

**6/116 chunks, 140/2,813 files, executed 3,439, passed 2,771,
failed 44, errors 0, skipped 624, wall 698 s, exit INCOMPLETE.**
Resume: same command with `--resume` against the snapshot (or a
fresh snapshot of the integrated wave-30 tree — plan will mismatch
once fixes land, as in waves 23–29).

## Queue: 44 failed → 40 root-fixed, 4 classified

Reproduced standalone first. After fixes, the 10 addressed queue
files: **294 passed, 19 skipped, 0 failed** (16 render3d env skips
by name, 2 attribution-clone skips by name, 1 pre-existing).
Adjacent: vision + wave20/wave30 live-proof 95 passed;
vision-fusion + update-health/updategate green. No assertion
weakened, nothing quarantined.

### Product root fixes

- **vision strict error-response** (`nomorals/tools/vision.py`):
  a budget-gated/failed vision dispatch returns an error response
  instead of raising; strict `extract` read it as an empty success
  and degraded to "(the model returned no usable description)"
  with `available: True`. Strict now raises `ModelError` naming
  the provider error; non-strict surfaces the error text.
- **updater layering scope** (`nomorals/os/update.py` +
  `tests/test_layering.py`): `scan_layering()` gained
  `include_untracked` (suite default True, M-6); the self-update
  health gate scans tracked-only, so an untracked stray — even a
  syntax error — cannot roll back a healthy update. Older trees
  fall back to the `NM_LAYERING_INCLUDE_UNTRACKED=0` env seam.
  The updater test now pins both scopes.

### Hermetic / contract test fixes (equal or stronger)

- **doc20p2_healing_wiring ×6**: test tools declared no capability
  (CR-7 rejects); now declare `fs.read` and call on the owner
  surface with explicit grant (wave-26 craftfonts pattern).
  Capability-less `none`+read_only was tried first and correctly
  denied at call time (not on the public allowlist) — not used.
- **gapfix_k4a_record ×3 + gapfix_vectorcraft ×2**: owner-grant
  harness for mocap/vectorcraft tool calls (bare system call stays
  denied by policy).
- **attribution ×2** (k4a echelon, vectorcraft): verify against
  upstream clones under `~/workspace/echelon-mining/…`, absent on
  this box and in isolated HOME; skip BY NAME when the clone is
  absent, full assertions where it exists.
- **render3d_rust ×16**: real Rust binary cannot provision on this
  box (rustup download refused, SSL wrong-version); golden/
  registry/provisioning tests skip BY NAME with the ladder's
  reason, run full where the binary exists.
- **media_f2 ×4**: stub vision provider now `zero_cost = True`
  (sibling pattern) so the router budget gate exempts the scripted
  chain; product fix above covers the real failure shape.
- **universal_llm_ollama ×3**: capabilities repinned
  (+`stream`, +`tools` — both real: `chat_stream`, tool_calls);
  chat error tests repinned to the error-response contract
  (`ok=False`, classified error named, no fake text).
- **passport ×1**: raw-DB secret scan now reads db + `-wal`
  sidecar (WAL writes may not be checkpointed) — stronger scan.
- **platform_downloaders ×1**: spotify dispatch is the download-
  family fallthrough; pin follows the real branch shape.
- **scheduler_deep ×1**: termux concurrency floor is 2 by design
  (small-thread systems get more lanes, never designed down to a
  single serial lane); pin renamed/repinned to 2, explicit-wins
  unchanged.

### Queue remaining: 4, classified, not edited

- **gapfix_cobalt ChainTests ×4** — direct-media chain against a
  localhost fixture server fails `stages=['direct']`, "the site
  refused or the media is gone/protected". Evidence: `yt_dlp` is
  absent from the sandbox venv, and the kit stage
  (`ResumeDownloader`, built for direct-media URLs; descriptor
  correctly resolves `extraction_rule='direct'` for the fixture
  URLs) never engages after the direct stage fails. Root is in
  the downloader chain ordering/fallthrough
  (`nomorals/media/downloader.py`), not the test: a direct file
  URL should land via the kit when yt-dlp is missing. Left for
  the downloader owner/integrator rather than blind-edited here;
  do not skip-by-name — the kit path is the product promise.

## Files changed (builder C, suite slice)

Product: `nomorals/tools/vision.py`, `nomorals/os/update.py`.
Tests: test_doc20p2_healing_wiring, test_gapfix_k4a_record,
test_gapfix_vectorcraft, test_render3d_rust, test_media_f2,
test_universal_llm_ollama, test_passport,
test_platform_downloaders, test_scheduler_deep,
test_updater_hardening, test_layering (scan scoping).
Docs: this file + `docs/SUITE_RUNTIME.md` wave-30 section.
Live-proof prep (same builder): `docs/WAVE30_LIVE_PROOF.md`.

Integrator note: test-file/test-function counts in README +
SUITE_RUNTIME need re-deriving after all wave-30 builders land
(this builder: +1 test file, +15 test functions).
No commit/push (integrator).
