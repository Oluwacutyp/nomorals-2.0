# Caps sweep — slice 240: triage the captcha failures and fix the dead-stub seam (13/13)

## What this slice did

Closes the whole recorded `test_captcha.py` cluster — the 13
service-path/SSRF failures from slice 198's note, re-verified
untouched by slice 233. Triage on pristine base proves all 13
share ONE root cause, and it is not the SSRF guard: **the tests
stub `urllib.request.urlopen`, a symbol production no longer
calls.** Since commit `73e1daf7` ("Fix audit 2026-12-09") every
HTTP call in `nomorals/tools/captcha.py` goes through
`http_urlopen` (`from ..core.http import http_urlopen`) — the
legacy `ServiceBackend._get` (`captcha.py:810`), the modern
`ServiceBackend._post_json` (`captcha.py:988`), and
`fetch_image_bytes` (`captcha.py:1538`, used by
`detect(..., fetch_bytes=True)`). The fakes are never invoked
(probe: call count 0), so the real `http_urlopen` runs, its
`HttpClient` SSRF check resolves `2captcha.com` through the
sandbox DNS sinkhole to `198.18.184.32` (`is_private=True`), and
the guard raises before any connect. The guard is correct —
on a real network `2captcha.com` resolves public and passes —
so the fix is test-side only: re-point all 17 patch sites in
`tests/test_captcha.py` at `cap.http_urlopen`, the seam
production actually uses. No production file touched, no guard
line touched, no `allow_private_ips` anywhere. The file is now
fully green (75/75). No other queue item touched.

Worktree `~/workspace/nomorals-2.0-gc-s240`, base `e33ffc9e`
(slice 239 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s240/tmp`. All probes
ran with isolated `HOME`/`NM_HOME`; plain runs used the real home
(leaks moved, not deleted — see Real-home note), isolated runs used
scratch `HOME`/`NM_HOME`.

## Triage — all 13 on pristine base

Full file on pristine base (`runs/captcha_before.txt` / `.xml`):
**75 collected, 62 passed / 13 failed / 0 skipped, 0 errors** —
the recorded 13, failset identical to slices 198/233. Every one
reproduced alone first (13 separate pytest processes,
`runs/alone_a1..a13.*`, all exit 1 with the same symptom).

| # | Test | Exact error (base, alone) | Cluster / root cause |
|---|---|---|---|
| 1 | `ServiceBackendTests::test_solve_v2_full_flow` | `CaptchaError: solver API unreachable: SSRF block: 2captcha.com resolves to private address 198.18.184.32` | A — dead stub seam (see below) |
| 2 | `ServiceBackendTests::test_solve_v3_sends_version_params` | same SSRF block | A |
| 3 | `ServiceBackendTests::test_solve_image_uses_base64` | same SSRF block | A |
| 4 | `AudioCaptchaTests::test_audio_service_solve_sends_audio_method` | same SSRF block | A |
| 5 | `NewTaskTypeTests::test_funcaptcha_sends_publickey` | same SSRF block | A |
| 6 | `NewTaskTypeTests::test_geetest_v4_sends_captcha_id` | same SSRF block | A |
| 7 | `NewTaskTypeTests::test_geetest_v3_sends_gt_challenge` | same SSRF block | A |
| 8 | `NewTaskTypeTests::test_proxy_passed_to_service` | same SSRF block | A |
| 9 | `NewTaskTypeTests::test_no_proxy_on_image_tasks` | same SSRF block | A |
| 10 | `SolverErrorClassTests::test_hard_error_trips_long_cooldown` | `AssertionError: 'zero balance' not found in 'solver api unreachable: ssrf block: 2captcha.com resolves to private address 198.18.184.32'` | A — same SSRF block, message-assertion shape |
| 11 | `SolverErrorClassTests::test_soft_error_backoff_is_transient` | `AssertionError: 'busy' not found in 'solver api unreachable: ssrf block: …'` | A — same SSRF block, message-assertion shape |
| 12 | `AuditTests::test_successful_solve_is_audited_without_key` | `AssertionError: False is not true` at `assertTrue(e["ok"])` — the solve failed (SSRF) so the audit records `ok: False` | A — consequence of the same SSRF block, not a second defect |
| 13 | `InlineImageTests::test_fetch_bytes_downloads_remote_image` | `AssertionError: b'\x89PNG…' != b''` — `detect(fetch_bytes=True)` swallows the SSRF block in its best-effort `except Exception` (`captcha.py:386-391`) and leaves `image_bytes` empty | A — consequence of the same SSRF block via `fetch_image_bytes`, not a second defect |

**One cluster, one root cause — classification: rig gap
(stale stub seam), not a production bug, not a guard defect,
not an env gap.** The 13 are not 13 defects: 11 fail directly
on the SSRF error, 1 is the audit of that same failed solve,
1 is the best-effort fetch swallowing that same block. There is
no second cluster in this file — the remaining 62 tests pass,
and the 4 other `urlopen`-patching tests in the file pass
vacuously (see below), which is the same seam, not another
cluster.

### Why the slice-233 seam does NOT apply here

Slice 233's seam was loopback: the test's own 127.0.0.1 server
needed a real `HttpClient` with `allow_private_ips=True`. Here
nothing is loopback and no real client is needed — the URL is a
public host (`2captcha.com`) that the sandbox DNS sinkholes to
the CGNAT benchmarking range, and the tests never wanted a real
connection at all: their fakes return canned bytes. The
applicable seam is the one production actually calls —
`cap.http_urlopen` — patched with the same fakes, so no network
happens and no guard decision is ever taken inside the test.
Patching `HttpClient` with `allow_private_ips=True` would also
have "worked" but would be the wrong shape: it would let the
real client dial the sinkholed address (and, per slice 233's
probe, a redirect hop onto the private network would not be
blocked under that flag). The `http_urlopen` stub keeps the
bypass inside the test process and the guard's default
untouched — the guard still fires on the exact same URLs when
the stub is absent (probe, `test_guard_still_fires`).

### Probe verdicts (pristine base, `probe_mechanism.py`, 5/5)

| Step | Verdict |
|---|---|
| DNS | `2captcha.com -> 198.18.184.32`, `example.com -> 198.18.184.33` — sandbox sinkhole; both `is_private=True`, `is_global=False` |
| Real `http_urlopen` on the service URL | `NoMoralsError: SSRF block: 2captcha.com resolves to private address 198.18.184.32` — the guard fires before any connect |
| `urllib.request.urlopen`-patched solve | raises the same SSRF `CaptchaError`; **fake call count 0** — the patch is dead |
| `cap.http_urlopen`-patched solve | `ok=True, token=TOKEN-ABC`, 3 fake calls — the live seam |
| `fetch_bytes`, urlopen-patched vs `http_urlopen`-patched | 0 bytes (the base failure) vs 58 bytes (the fixed shape) |
| Guard still fires (unstubbed) | `2captcha.com` → SSRF block; `http://10.255.255.1/x.wav` → SSRF block |

History: `git log -S http_urlopen -- nomorals/tools/captcha.py`
points at `73e1daf7` ("Fix audit 2026-12-09") for the seam
move; the tests were written against `urllib.request.urlopen`
and never updated. The guard itself (`core/http.py:559,564`)
rejects `is_private / is_loopback / is_link_local /
is_multicast / is_reserved` unless `allow_private_ips` — the
`198.18.0.0/15` benchmarking range is `is_private=True` in
`ipaddress`, so the block is the guard working as designed
against this sandbox's DNS, not a misclassification.

### The same seam, passing for the wrong reason (×3 + 1 tripwire)

`probe_vacuous.py` (3/3) proves three currently-passing tests
also ride the dead seam and pass only because the SSRF error
satisfies their assertions:

| Test | What it pins | What actually happens on base |
|---|---|---|
| `ServiceBackendTests::test_api_error_raises` | `CaptchaError` from an `ERROR_KEY_DOES_NOT_EXIST` body | raises the SSRF `CaptchaError`; fake call count **0** — the error body is never seen |
| `ServiceBackendTests::test_timeout_raises` | `CaptchaError` after 30 `CAPCHA_NOT_READY` polls | raises the SSRF `CaptchaError` at once; fake call count **0** — the poll loop never runs |
| `InlineImageTests::test_fetch_bytes_failure_leaves_empty_bytes` | empty bytes when the fetch raises `OSError` | empty bytes, but from the SSRF block — the `OSError` fake is never reached |
| `InlineImageTests::test_default_detect_stays_pure_no_network` | no fetch when `fetch_bytes=False` | genuinely passing (no fetch happens); the `AssertionError` tripwire is live but guards the wrong symbol |

These four are the same cluster by mechanism, so the fix
re-points them too — after the fix they pass for the right
reason (the fakes are actually reached), and the tripwire
guards the seam production actually uses. No test is deleted
and no assertion is weakened.

## Fix

Test-only, `tests/test_captcha.py` (22 insertions / 23
deletions, 1 file). No production file touched. No limit, cap,
or behaviour changed. No test deleted.

- All 17 `mock.patch.object(..., "urlopen", ...)` sites
  re-pointed at `mock.patch.object(cap, "http_urlopen", ...)`:
  6× `mock.patch.object(urllib.request, "urlopen", fake)`
  (ServiceBackendTests ×5, AuditTests ×1), 7×
  `mock.patch.object(cap.urllib.request, "urlopen", fake)`
  (NewTaskTypeTests ×5, SolverErrorClassTests ×2), 3× the
  multi-line `cap.urllib.request` form (InlineImageTests ×3),
  1× `fake_urlopen` (AudioCaptchaTests).
- `import urllib.request` removed — it was used only by the
  patches (ruff confirms: no new F401; the after-count is the
  same 7 pre-existing findings, see Ruff).
- Helper docstrings / local names renamed to the seam they
  fake: `_stub_http` "Fake http_urlopen", `_FakeHTTP`
  "Minimal http_urlopen double", `fake_urlopen` →
  `fake_http` (×4).
- The fakes themselves are unchanged in shape: `_stub_http`'s
  `fake_http(req, timeout=None)`, `_FakeHTTP.__call__(req,
  timeout=30)`, and the audio `fake_http(req, timeout=30)`
  all accept the `(Request, timeout=30)` call production
  makes, and return context managers with `.read()` — the
  protocol `http_urlopen`'s callers use (`with http_urlopen(...)
  as resp: body = resp.read()`).

Not done: no `allow_private_ips` / `allow_loopback` parameter
was added anywhere, no production knob was created, and
`_check_ssrf` itself is untouched (the diff contains no
production line at all). The guard's default is unchanged
everywhere.

## Before / after

### Target tests (alone)

| | before (alone, 13 separate processes) | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|
| all 13 targets | **0 / 13** (each exit 1, same symptom as the full run) | **13 / 13** | **13 / 13** | **13 / 13** |

(Three after-runs, all 13/13.)

Negative control: the fixed file was copied to scratch, the
base blob restored over the worktree copy via
`git show e33ffc9e:tests/test_captcha.py` (no stash), the 13
targets re-run — **all 13 fail again with the identical
failset** (`runs/targets_afternegctrl.xml`: 13 failures, the
same 13 names). The fixed file was then restored from the
scratch copy; `git diff --stat` back to exactly the fix (1
file, 22 insertions / 23 deletions). The re-point is what
flips the tests.

### Touched file in full

| File | before | after |
|---|---|---|
| `tests/test_captcha.py` (75 tests, none added/removed) | 62 / 13 / 0 | **75 / 0 / 0** |

The file is now fully green. The failset diff against before
is exactly the 13 fixed tests; no other flip.

### Commerce organ tests (13 files + guard, slice 194/195 list)

| | slice 239 after (plain) | after (plain) |
|---|---|---|
| collected | 298 | **298** |
| passed / failed / skipped | 293 / 5 / 0 (+0 errors) | **293 / 5 / 0 (+0 errors)** |
| failure-set diff | — | **empty** (only the failset header path differs) |

The after run reproduces slice 239's after-set exactly
(298:293/5/0, failset identical). The 5 remaining failures
are the triage leftovers, unchanged: camel ×1, matplotlib
×1, pass91 ×3 (pandas ×2, health-loop ×1 — all env gaps, no
installs). Run time ~5m28s, single attempt, completed cleanly.

### Social organ tests (49 files, slice-165 definition)

| | slice 239 after (plain / isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (+0 errors) | **1035 / 2 / 1 (+0 errors)** | **1035 / 2 / 1 (+0 errors)** |
| failure set | G ×2 (`cryptography` missing) | **identical to slice 239's after set** (diff empty apart from the failset header path) | **identical to plain after** and to slice 239's isolated after set |

Plain run: ~17m29s (1048.714 s), single attempt, completed
cleanly. Isolated run: ~19m14s (1154.204 s), single attempt,
completed cleanly. No test flips in either direction —
expected: this slice touches no production code and no
social-set file.

### Neighbours — standard 9-file set (250 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | after plain | after isolated |
|---|---|---|
| collected | 250 | 250 |
| passed / failed / skipped | **249 / 0 / 1** | **249 / 0 / 1 — identical** |
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable) | same |

No live-test flake on either run this slice (slice 227's
`archive.org` flake did not recur). Plain ~3m00s, isolated
~2m56s, single attempt each, both completed cleanly.

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply; ruff run from inside the
worktree, `~/.venv-s10/bin/ruff`):

| file | base | after |
|---|---|---|
| `tests/test_captcha.py` | 7 pre-existing (I001 ×1, SIM117 ×4, F841 ×1, F401 ×1 — the unused `browser` import in `test_check_captcha_stashes_token`) | **same 7, identical rule codes** (line numbers shift past the removed import line, e.g. SIM117 249 → 248; nothing new) |

No new ruff finding from this slice. The pre-existing
findings (unsorted import block, nested-`with` SIM117s, the
unused `backend` assignment in the audit test, the unused
`_bmod` import) are untouched — style debt, not this slice.

## Clock ratchet

No clock reads added or removed — the fix re-points mock
patch targets and renames locals; no `time.time()` /
`datetime.now()` calls anywhere in the diff — so
`tests/test_no_direct_clock.py` needs no re-pin and was not
re-pinned. Its state: **2/2 at base and after** (slice 229
closed the drift; pinned total unchanged).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s240/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s240/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s240/tmp`.

- Exit code: **0**, single attempt, ~3m40s (220.160 s),
  captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks).
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–239. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s240/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work (8,703 files) and after all plain
runs. The plain pytest runs leaked 6 test files into the real
home — the usual failure telemetry
`~/.nomorals/failures/museum.json` and five generated voice
intros `~/.nomorals/social/voice_intros/prof_*.wav`. Per the
slice-57 lesson, all 6 were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s240/realhome_leaked/`. Final
file-list diff vs the before snapshot: nothing — the real home
is exactly as it was by file list.

Content note (two store files, verified and left in place —
the suite's own recordings from required plain runs): the
`~/.nomorals/data/captcha/audit.jsonl` store holds 20 lines,
all dated 2026-12-21, all `backend: takeover, ok: false` —
the `TakeoverNotifyTests` in the captcha file call
`cap.solve(backend="takeover")` without isolating
`NOMORALS_CAPTCHA_DIR`, so the audit lands in the real home
(the after run's entries are timestamped 17:18:22); and
`~/.nomorals/failures/media-download-failures.json` holds 3
entries (mtime 18:02, the neighbours/social live tests). No
probe pollution: every probe ran with isolated `NM_HOME`, and
the probe rigs' limiter/audit writes are verified sitting in
the scratch isolated homes, not the real home.

## Census

Regen was required: the fix removes one non-blank,
non-comment line (`import urllib.request`), so
`tests/test_stale_numbers.py` failed at the first after-check
on `test_test_and_line_counts_in_docs` (expected
`2,264,128 non-blank`, docs still said `2,264,129`).
Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py`:
total lines 2,264,129 → **2,264,128** (−1), test
functions 53,335, test files 2,561, total files 5,868,
`nomorals/` lines 1,472,367, `nomorals/` files 3,280 — all
unchanged. README.md updated in 3 spots and
`docs/SUITE_RUNTIME.md` updated (branch
`feat/games-classes-improve-slice240`, same date 2026-12-21) in
the same commit; no `.py` file was added or removed between the
final regen and the commit.
`tests/test_stale_numbers.py` **7/7** after regen (it was
7/7 at base too, and failed 6/7 before the regen).
`tests/test_no_direct_clock.py` **2/2** at base and after.

## Leftovers

- The remaining commerce-organ failures, unchanged by this slice
  (**5 failures, 0 errors**): camel ×1, matplotlib ×1, pass91
  ×3 (pandas ×2, health-loop ×1 — all env gaps, no installs).
- The remaining social-organ failures, unchanged by this slice:
  **2 failures, 0 errors** — G ×2, `cryptography` missing in
  this cell: `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
  `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`.
  (No installs — do not install `cryptography`.)
- The picklist floor's ambiguous shapes (bare-title repost by a
  fan uploader; cover by a different artist — slice 239 probe
  #4/#5/#6) remain a behaviour decision for a later slice or
  the owner.
- The 51 pre-existing picklist-file failures recorded by slice
  239 remain left for a later slice's triage.
- The 4 `test_tools_sweep.py` registry-drift failures from
  slice 198's note remain untouched (a later slice).
- Note for a later slice: no other test file in the repo stubs
  the captcha `urlopen` seam (`grep -rln` for the pattern finds
  only `tests/test_captcha.py` and `tests/taxonomy.py`, and
  `taxonomy.py` only names the file) — the dead seam is closed
  in the one file that had it. The neighbouring captcha files
  (`test_tools_captcha_failures.py`,
  `test_pass78_captcha_estate.py`, `test_step8_captcha.py`)
  do not patch `urlopen` at all.

## Files changed

- `tests/test_captcha.py` — the 17 patch sites re-pointed from
  the dead `urllib.request.urlopen` seam to `cap.http_urlopen`
  + the now-unused `urllib.request` import removed + helper
  docstrings / fake names updated (22 insertions / 23
  deletions).
- `README.md` — census re-pin, 3 spots (2,264,128 lines;
  53,335 test functions; branch slice240).
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers;
  branch slice240).
- `docs/CAPS_SWEEP_SLICE240.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s240/` —
  `failset.py` (junitxml extractor),
  `social_files.txt` (organ file list), `run_commerce.sh` /
  `run_social.sh` / `run_n9.sh` (repeat runners), `runs/`
  (captcha before/after + targets before-alone ×13 +
  targets after ×3 + negctrl + stale/ratchet base/after +
  commerce after + social plain + isolated + neighbours plain
  + isolated `.txt/.xml`, `*_failset.txt` files),
  `ruff/` (base blob + base/after outputs), `doctor.log`,
  `iso_home_probe/` + `iso_nmhome_probe/` (probe homes) +
  `iso_home_alone_a*/` + `iso_nmhome_alone_a*/` (alone-run
  homes) + `iso_home_tgt_*/` + `iso_nmhome_tgt_*/`
  (target after-run homes) + `iso_home_social_after*/` etc.
  (organ isolated homes), `nm_home_doctor/` +
  `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the moved files),
  `negctrl_base_test_captcha.py` /
  `negctrl_fixed_test_captcha.py` (negative-control sources),
  `probe_mechanism.py` / `probe_mechanism.txt` /
  `probe_mechanism2.txt` (DNS + guard + dead/live seam),
  `probe_vacuous.py` / `probe_vacuous.txt` (the 3 vacuous
  passers), `apply_fix.py` (codepoint-derived edit),
  `regen_after.txt` (live census numbers), `tmp/` (pytest
  TMPDIR).
