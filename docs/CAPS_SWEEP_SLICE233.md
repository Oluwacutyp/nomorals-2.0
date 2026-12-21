# Caps sweep — slice 233: the SSRF loopback seam ×2, plus the resume-total bug it unmasked

## What this slice did

Fixes commerce cluster G from slice 231's triage — the SSRF loopback
seam ×2, the next largest fixable commerce cluster after slice 232
fixed cluster B (registry gate ×2). Both tests fetch the rig's own
127.0.0.1 file server through `tools/media.download`, whose direct
fallback builds `HttpClient` with the SSRF guard's default (block
loopback/private), so the guard refuses the test's own server.

The fix is shape (b) from the task — the tests' rig passes the
allowlist through an existing seam — not a new production knob: the
two tests run their download inside `mock.patch` of
`nomorals.core.http.HttpClient` with a factory returning a real
client with `allow_private_ips=True`, exactly the seam
`tests/test_downloads_pass53.py::_real_client_factory` already uses
for the same `_download_direct` against the same 127.0.0.1 server
shape. No production file gains an SSRF bypass: `download()` fetches
caller-supplied URLs (the `media_download` tool takes a URL from
chat), so an `allow_loopback` knob on that path would be a bypass
parameter on untrusted input — the exact leak the task forbids.
The guard's default is unchanged everywhere; four new tests pin
that it still fires.

The seam fix unmasked a second, distinct defect in the second
target (slice-231's layered pattern): the download succeeded but
`pct` stuck at 50, because `HttpClient.request`'s stream-to total
added the resume `start_byte` unconditionally even when the server
answered the Range with a 200 and the file was rewritten from
zero — a doubled total (131072 for a 65536-byte file). Fixed at
cause in `nomorals/core/http.py`: the total now derives from
`written` (0 on a 200, `start_byte` on a 206), so a 206 keeps its
old total exactly and a 200 reports the true Content-Length.
One production file touched, one line of behaviour, plus a
regression test that fails on base with the doubled total.

Worktree `~/workspace/nomorals-2.0-gc-s233`, base `f16bf8ab`
(slice 232 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s233/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The defects (verified on pristine base before fixing)

Both targets reproduced alone on base (`runs/targets_before.txt`),
with the identical symptom:

- `test_gapfix_music_engine.TestSharedProgressSink::test_music_bytes_already_flow_on_base`:
  `NoMoralsError: SSRF block: private address 127.0.0.1 in 'http://127.0.0.1:36367/song.wav'`
- `test_gapfix_music_engine.TestSharedProgressSink::test_music_download_reports_through_shared_sink`:
  same `SSRF block: private address 127.0.0.1 …` (port varies per run)

Mechanism, traced on pristine base (probe `probe_ssrf.py`):

1. yt-dlp is not installed in this cell (`import yt_dlp` →
   `ModuleNotFoundError`, no `yt-dlp` binary), so
   `tools/media.download` (`nomorals/tools/media.py:369-427`)
   falls through to `_download_direct` (line 427).
2. `_download_direct` (`media.py:790-855`) builds its client at
   line 822 as `HttpClient(timeout=600.0, proxy_url=proxy)` — no
   `allow_private_ips`, so the default `False` applies.
3. `HttpClient._check_ssrf` (`nomorals/core/http.py:535-565`)
   rejects any literal or resolved address that is private /
   loopback / link-local / multicast / reserved unless
   `allow_private_ips` is set, and `request()` re-runs the check
   on every redirect hop. The test's `_LocalHTTPServer` binds
   `127.0.0.1`, so hop 1 is refused before any connect.

Why shape (b), not a production opt-in (a): the guard already has
a safe seam — the `HttpClient` constructor's `allow_private_ips`
flag, which a test can inject by patching the symbol
`_download_direct` looks up at call time (the import is inside
the function, `media.py:805`). `test_downloads_pass53.py:265-279`
proves it for the same function and the same server shape: its
`_real_client_factory` returns a real client with
`allow_private_ips=True` and its two `_download_direct` tests pass
against a 127.0.0.1 server. A blanket boolean is NOT a safe
production seam — the probe proved it: with
`allow_private_ips=True`, a loopback URL that 302-redirects to
`http://10.255.255.1/x.wav` is NOT blocked (the per-hop re-check
uses the same flag, so the redirect hop is allowed and the dial
only fails on the sandbox's EPERM). A loopback opt-in on
`download()` would therefore let a user-supplied loopback URL
redirect onto the private network. The rig-local patch keeps the
bypass inside the test process, scoped to the two tests' own
download calls, and production never sees it.

Why the factory binds the real class at module level: the first
attempt imported `HttpClient` inside the factory, which resolved
to the mock itself while the patch was active (`TypeError:
<MagicMock …> got multiple values for keyword argument
'allow_private_ips'`). `test_downloads_pass53.py` binds
`_RealHttpClient` at module level for the same reason; this slice
does the same (`test_gapfix_music_engine.py:36`).

The second defect (unmasked by the seam fix, probe `probe_pct.py`):
with the guard relaxed, the second target's download lands but
`snapshot()["pct"] == 50`, not 100. The rig serves from the same
directory the download lands in, so the destination file already
exists at full size and the client resumes with
`Range: bytes=65536-`; the rig's server ignores Range and answers
200 with the whole file. `HttpClient.request` (`http.py:670-673`,
old order) computed `total = start_byte + Content-Length`
(131072) but reset `written` to 0 on the 200 — one progress event
`(65536, 131072)`, so `pct = 50`. The 200-after-Range total is
wrong in production too, not just in this rig: any resumed
download whose server ignores the Range reports a total too big
by `start_byte` and its percentage can never reach 100. The
`written` reset and the `total` computation disagreed in the same
block — that is the bug, fixed at cause (see Fix).

## Fix

Two files, 152 insertions / 6 deletions (plus census re-pins).

`tests/test_gapfix_music_engine.py` (+143/−5, the test file):

- New module-level `_loopback_client_factory`
  (`test_gapfix_music_engine.py:100-116`): a real `HttpClient`
  built exactly as production builds it, except
  `allow_private_ips=True`; `_RealHttpClient` bound at module
  level (line 36) so the factory keeps the real class while the
  patch is active. Only ever installed by a test's `mock.patch`
  around its own download call.
- The two target calls run inside
  `mock.patch("nomorals.core.http.HttpClient",
  side_effect=_loopback_client_factory)` (lines 398-400 and
  423-425); the stale `CONTROL (passes on base)` docstring on
  the first target is corrected to describe the seam.
- New class `TestDownloadLoopbackSeam` (line 476), four tests —
  three guard-still-fires pins and one regression test for the
  resume-total fix (see Guard-still-fires proof below). No
  `time.time()` / `datetime.now()` calls anywhere in the new
  code, so the clock ratchet needs no re-pin.

`nomorals/core/http.py` (+9/−1, production):

- `HttpClient.request` stream-to block (`http.py:670-687`): the
  `mode`/`written` decision now precedes the `total`, and the
  total derives from `written` — `total = written +
  int(Content-Length or 0)`. On a 206 `written == start_byte`,
  so the total is unchanged (`start_byte` + remaining); on a
  200 `written == 0`, so the total is the true Content-Length.
  Behaviour changes only when `start_byte > 0` and the status
  is not 206. The other `stream_to` callers are unaffected in
  practice: the Drive connector never passes `resume=True`
  (`start_byte` is always 0 there), and `HttpClient.download`
  defaults `resume=True` and gets the corrected total too.

Not done: no `allow_private_ips` / `allow_loopback` parameter was
added to `download()` or `_download_direct`, no tool parameter
exposes it, and `_check_ssrf` itself is untouched (the diff
contains no guard line). Production fetches of untrusted URLs
keep the default guard exactly as before.

## Guard-still-fires proof

New class `TestDownloadLoopbackSeam`
(`tests/test_gapfix_music_engine.py:476-583`), all passing in
all three after-runs (and in the final full-file run):

- `test_loopback_blocked_without_the_seam` — the default
  `download()` of the rig's own 127.0.0.1 server URL raises
  `NoMoralsError` matching `SSRF block`. The guard fires on the
  exact URL the targets fetch.
- `test_private_ip_blocked_without_the_seam` — the default
  `download("http://10.255.255.1/x.wav")` raises `SSRF block`;
  the guard fires before any connect is attempted, so no
  network is needed.
- `test_redirect_to_private_ip_blocked` — a loopback server that
  302-redirects to `http://10.255.255.1/x.wav`: the default
  `download()` raises `SSRF block` (hop 1 is loopback, so the
  chain is refused before the redirect is followed), and a
  direct probe shows `HttpClient()._check_ssrf(
  "http://10.255.255.1/x.wav")` raises `SSRF block` too — the
  redirect target itself is blocked by the per-hop check
  (`request()` re-runs `_check_ssrf` on every hop), so a hop
  landing on a private IP is refused even if hop 1 had passed.
  (A first hop that passes the default guard and then redirects
  to a private IP cannot be staged in this cell without public
  network; the two-part proof — chain refused at hop 1, target
  refused by the per-hop check — is the honest form of it here.)
- `test_resumed_download_answered_with_200_reports_true_total`
  — the resume-total regression test: with the seam, the
  download of the pre-existing 65536-byte file reports exactly
  `(65536, 65536)` and `bytes == 65536`.

The probe that rules out the blanket-boolean shape is kept in
scratch (`probe_ssrf.py`, step 4): with
`allow_private_ips=True`, the loopback→10.x redirect is NOT
blocked — the guard does not fire and the dial only fails on the
sandbox's EPERM. That is why the fix is rig-local, not a
production opt-in.

## Before / after

### Target tests (alone)

| | before (alone) | after run 1 | after run 2 | after run 3 | final* |
|---|---|---|---|---|---|
| `test_music_bytes_already_flow_on_base` | **0 / 1** (`SSRF block: private address 127.0.0.1`) | **1 / 1** | **1 / 1** | **1 / 1** | **1 / 1** |
| `test_music_download_reports_through_shared_sink` | **0 / 1** (same SSRF block) | **1 / 1** | **1 / 1** | **1 / 1** | **1 / 1** |
| new `TestDownloadLoopbackSeam` (4 tests) | — (did not exist) | **4 / 4** | **4 / 4** | **4 / 4** | **4 / 4** |

\* Final: one more 6-test run on the committed content after the
SIM117 ruff fix (see Ruff) — 6/6. The three after-runs were on
the same target code; the ruff fix touched only a guard test's
`with` shape.

Negative control, two stages (no stash; base blobs via
`git show f16bf8ab:…`, fixed files restored from scratch copies,
`git diff --stat` back to exactly the fix):

- **Stage (a)** — both files at base: both targets fail again
  with the identical symptom (`SSRF block: private address
  127.0.0.1 in 'http://127.0.0.1:45399/song.wav'`).
- **Stage (b)** — fixed test file + base `http.py`: target 1
  passes (the seam alone fixes it), target 2 fails
  `assert 50 == 100`, and the resume-total test fails with
  `[(65536, 131072)]` — proving the production fix is
  load-bearing for the second target. The three guard tests
  pass on base `http.py` (they pin unchanged default behaviour).
- **Stage (c)** — both files fixed: 6/6.

### Touched files in full

| File | before | after |
|---|---|---|
| `tests/test_gapfix_music_engine.py` (23 → 27 tests, +4 new) | 20 / 3 | **26 / 1** |
| `nomorals/core/http.py` covering files (5 files: `test_core_http_failures.py`, `test_http_dead_endpoints.py`, `test_downloads_pass53.py`, `test_d17p3_proxy_adoption.py`, `test_drive_connector.py`) | 66 / 0 | **66 / 0** |

The 1 remaining in the music file is the triage leftover
`TestChartFonts::test_matplotlib_rung_registers_stocked_font`
(env gap, matplotlib missing). The http-covering files are
unchanged before → after (before-counts via base-blob restore of
both touched files, then fixed files restored).

### Commerce organ tests (13 files + guard, slice 194/195 list)

| | before (plain) | after (plain) |
|---|---|---|
| collected | 292 | **296** (+4 new tests) |
| passed / failed / skipped | 283 / 9 / 0 (+0 errors) | **289 / 7 / 0 (+0 errors)** |
| failure-set diff | — | **exactly the 2 cluster-G tests, fail → pass; no other flip** |

The before run reproduces slice 232's after-set exactly
(292:283/9/0, failset identical apart from the header path).
289 = 283 + 2 flipped + 4 new; 7 = 9 − 2. The 7 remaining
failures are the triage leftovers, unchanged: camel ×3,
matplotlib ×1, pass91 ×3 (pandas ×2, health-loop drift ×1).

### Social organ tests (49 files, slice-165 definition)

| | slice 232 after (plain / isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (+0 errors) | **1035 / 2 / 1 (+0 errors)** | **1035 / 2 / 1 (+0 errors)** |
| failure set | G ×2 (`cryptography` missing) | **identical to slice 232's after set** (diff empty apart from the failset header path) | **identical to plain after** and to slice 232's isolated after set |

Plain run: ~17m, single attempt, completed cleanly.
Isolated run: ~19m, single attempt, completed cleanly.
No test flips in either direction — expected: this slice touches
no social-set file, and the one production change (the
stream-to progress total) moves no social test.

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
| skip | `test_9_boomplay_search_live` | same |

No live-test flake on either run this slice (slice 227's
`archive.org` flake did not recur).

### Captcha SSRF-adjacent tests (slice 198's note)

This slice touches `nomorals/core/http.py`, the file that
contains the SSRF guard — but the diff contains no guard line
(`_check_ssrf` untouched), so the 13 `test_captcha` failures
were run before → after anyway to prove it empirically:
`tests/test_captcha.py` **13 failures before, 13 failures
after, failset identical** (modulo header) — the same 13
slice 198 recorded (service-backend solve paths; the sandbox
SSRF-blocks `2captcha.com`, plus the two
`SolverErrorClassTests` cooldown pins and the `AuditTests` audit
pin that ride the same service path). Untouched by this slice.

### Adjacent find, re-recorded

`tests/test_play_delivery_contract.py` alone: **19 collected,
13 passed / 6 failed / 0** — the same 6 failures slice 232
recorded (2 cluster-A stale plain-header pins, 4 unrelated).
Untouched, left for a later slice.

## Ruff on the touched files

Base blobs vs after (base read via `--stdin-filename` so the
test-file import rules apply; ruff run from inside the worktree):

| file | base | after |
|---|---|---|
| `tests/test_gapfix_music_engine.py` | clean | **clean** (after fixing 1 new SIM117 during the slice — nested `with` in `test_loopback_blocked_without_the_seam`, combined into one `with` statement; the fix changed no test semantics and the file re-verified 27:26/1 after it) |
| `nomorals/core/http.py` | 19 pre-existing findings | **same 19, identical** (rule codes identical; line numbers shift past the added comment block, e.g. SIM105 713 → 726; nothing new) |

No new ruff finding from this slice.

## Clock ratchet

No clock reads added or removed — the fix patches a client
factory and reorders a total computation; the new tests call no
`time.time()` / `datetime.now()` — so `tests/test_no_direct_clock.py`
needs no re-pin and was not re-pinned. Its state: **2/2 at base
and after** (slice 229 closed the drift; pinned total unchanged).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s233/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s233/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s233/tmp`.

- Exit code: **0**, single attempt, ~228 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks).
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–232. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s233/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work (8,702 files) and after all plain runs.
The plain pytest runs leaked 6 test files into the real home — the
usual failure telemetry `~/.nomorals/failures/museum.json` and five
generated voice intros
`~/.nomorals/social/voice_intros/prof_*.wav`. Per the slice-57
lesson, all 6 were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s233/realhome_leaked/`. Final diff
vs the before snapshot: nothing — the real home is exactly as it
was.

## Census

Regen was required: the fix adds 4 test functions and a net +103
non-blank, non-comment lines, so
`tests/test_stale_numbers.py` failed at the first after-check on
`test_test_and_line_counts_in_docs` (expected `53,331`,
docs still said `53,327`). Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py`:
total lines 2,263,910 → **2,264,013** (+103), test
functions 53,327 → **53,331** (+4), test files 2,561, total
files 5,868, `nomorals/` lines 1,472,361 → **1,472,362** (+1:
the `total = …` line split over two), `nomorals/`
files 3,280 — all else unchanged. README.md updated in 3
spots and `docs/SUITE_RUNTIME.md` updated (branch
`feat/games-classes-improve-slice233`, same date
2026-12-21) in the same commit; no `.py` file was added
or removed between the final regen and the commit.
`tests/test_stale_numbers.py` **7/7** after regen (it was
7/7 at base too, and failed 6/7 before the regen).
`tests/test_no_direct_clock.py` **2/2** at base and after.

## Leftovers

- The remaining commerce-organ failures, unchanged by this slice
  (**7 failures, 0 errors**): camel ×3 (chart-deterministic
  env gap, PIL flat-series `ZeroDivisionError` production bug,
  ensure_job stale pin), matplotlib ×1 (env gap),
  pass91 ×3 (pandas ×2 env gap, health-loop verifier drift ×1).
  Cluster G is now closed. The largest remaining fixable cluster
  is the camel stale pin / PIL bug at ×1 each (or the env gaps,
  which need installs and are excluded).
- The remaining social-organ failures, unchanged by this slice:
  **2 failures, 0 errors** — G ×2, `cryptography` missing in
  this cell: `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
  `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`.
  (No installs — do not install `cryptography`.)
- Adjacent, outside both organs:
  `tests/test_play_delivery_contract.py` fails **6 of 19 alone**
  (re-run this slice; identical to slice 232's set). 2 of the 6
  are the same cluster-A stale plain-header pin
  (`test_namesake_skipped_real_match_sent`,
  `test_template_filename_replaced_by_real_identity`) — the same
  cluster A root cause in another file, left for a later slice;
  the other 4 are unrelated (namesake picklist wording,
  blocked-on-c-report `send_file` expectation, picklist-token
  regex, e2e namesake chain).
- The 13 `test_captcha.py` service-path/SSRF failures (slice
  198's note) are unchanged by this slice (proven before →
  after, failset identical) and remain left for a later slice;
  the sandbox SSRF-blocks `2captcha.com`.

## Files changed

- `tests/test_gapfix_music_engine.py` — the
  `_loopback_client_factory` seam (the
  `test_downloads_pass53.py` shape) on the two target calls, the
  corrected docstring, and the new `TestDownloadLoopbackSeam`
  (3 guard-still-fires pins + 1 resume-total regression test)
  (138 insertions / 5 deletions).
- `nomorals/core/http.py` — the stream-to total now derives from
  `written`, so a 200-after-Range reports the true
  Content-Length instead of a doubled total (14 insertions /
  1 deletion, comment included; no guard line touched).
- `README.md` — census re-pin, 3 spots (2,264,013 lines;
  53,331 test functions; branch slice233).
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers;
  branch slice233).
- `docs/CAPS_SWEEP_SLICE233.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s233/` —
  `failset.py` (junitxml extractor),
  `social_files.txt` (organ file list), `run_commerce.sh` /
  `run_social.sh` / `run_n9.sh` (repeat runners), `runs/`
  (base checks + commerce before/after + targets before/after
  ×3 + final targets + negctrl stages a/b/c + files before/after
  (music + http-covering) + stale before-regen / after-regen +
  ratchet + social plain + isolated + neighbours plain +
  isolated + captcha before/after + play-delivery-contract
  `.txt/.xml`, `*_failset.txt` files), `ruff/` (base blobs +
  base/after outputs), `doctor.log` (exit 0, 14 ✓ / 8 ✗),
  `iso_home_after_iso/` + `iso_nmhome_after_iso/` (social
  isolated homes) + `iso_home_n9_after_plain/after_iso/` +
  `iso_nmhome_n9_after_plain/after_iso/` (neighbours isolated
  homes), `nm_home_doctor/` + `doctor_home/` (isolated doctor
  homes), `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the moved files),
  `negctrl_fixed_test_gapfix_music_engine.py` /
  `negctrl_fixed_http.py` (negative-control restore sources),
  `probe_ssrf.py` / `probe_ssrf.txt` (guard mechanism + the
  blanket-boolean redirect hole),
  `probe_pct.py` / `probe_pct.txt` (the doubled-total
  `(65536, 131072)` progress event),
  `regen_after.txt` (live census numbers), `tmp/` (pytest TMPDIR).
