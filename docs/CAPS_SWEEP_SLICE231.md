# Caps sweep — slice 231: triage the commerce failures and fix the music-card stale pins

## What this slice did

Triage of the commerce organ's 15 pre-existing failures (recorded at
slice 195: 276 passed / 15 failed / 0 over 291 tests), reproduced on
pristine base and classified into 7 clusters by root cause. The
largest fixable cluster — the music-card stale pins, ×4 — is fixed:
`tests/test_gapfix_music_engine.py::TestMusicCard` pinned the plain
render ("Devon music engine 💥", fullwidth titles, plain artist
names) while production renders the design system's styled forms
(double-struck header, script names), the settled contract pinned
literally by the passing sibling suites. Test-only re-pin, slice-230
pattern, plus one negative control. No production code is touched.
No other queue item touched.

Worktree `~/workspace/nomorals-2.0-gc-s231`, base `d33e9e4a`
(slice 230 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s231/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## Triage — the 15 commerce failures on pristine base

Commerce organ run on pristine base (`runs/commerce_before_plain.txt`
/ `.xml`, ~6 min): **291 collected, 276 passed / 15 failed / 0
skipped, 0 errors** — the recorded 15, exactly. Every one
reproduces alone (camel 4-alone `runs/triage_camel_alone.txt`,
music file-alone `runs/triage_music_alone.txt`, pass91 file-alone
`runs/triage_pass91_alone.txt`).

| # | Test | Exact error (base) | Cluster / root cause |
|---|---|---|---|
| 1 | `test_gapfix_camel::test_chart_deterministic` | `AssertionError: assert 'pil' == 'matplotlib'` | **C — env gap.** matplotlib is not installed in this cell (`ModuleNotFoundError`); the chart falls back to the pil rung. No installs. |
| 2 | `test_gapfix_camel::test_chart_true_start_date_not_watch_date` | `AttributeError: 'NoneType' object has no attribute 'started_at'` — `chart_for` returns `None` | **D — production bug (1 test).** Probe `probe_chart.py`: a single-point / flat series makes `_render_chart_pil` divide by zero — `span = max(hi - lo, 1)` is 1, the `int(span * 0.05)` padding is 0, `span` recomputes to 0, `_y` raises `ZeroDivisionError`, and `chart_for` swallows it into `None`. |
| 3 | `test_gapfix_camel::test_ensure_job_idempotent` | `assert first == second` — `{'scheduled': True, 'already_scheduled': False, 'status': 'created'} != {'scheduled': False, 'already_scheduled': True, 'status': 'unchanged'}` | **E — stale pin (1 test).** `ensure_job`'s documented contract (slice 59/66 note in `nomorals/scheduler/ensure.py`) returns a status dict, never the stored job: the first call is `created`, the second `unchanged`. `first == second` is impossible under that contract. |
| 4 | `test_gapfix_commerce::test_tool_tax_and_products` | `AssertionError: CapabilityDenied(code='policy.denied', message="actor 'system' lacks 'network'")` | **B — registry capability gate.** `ToolRegistry.call` denies actor `'system'` before the `commerce` tool closure ever runs (same gate as slice 194's probe note). Whether the tool test should run with a capability-granting actor is a separate policy question, out of this slice. |
| 5 | `test_gapfix_music_engine.TestMusicCard::test_card_is_text_art_with_header_and_fullwidth_title` | `assert 'Devon music engine 💥' in card` — card carries `💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥` | **A — stale pins (FIXED, ×4).** See diagnosis below. |
| 6 | `test_gapfix_music_engine.TestMusicCard::test_card_handles_long_titles_and_empty` | `assert 'Some Artist With An Equally Long Name' in card` — artist line is `🎤 𝒮ℴ𝓂ℯ 𝒜𝓇𝓉𝒾𝓈𝓉 𝒲𝒾𝓉𝒽 𝒜𝓃 ℰ𝓆𝓊𝒶𝓁𝓁𝓎 ℒℴ𝓃ℊ 𝒩𝒶𝓂ℯ` | **A — stale pins (FIXED).** Same cluster. |
| 7 | `test_gapfix_music_engine.TestMusicCard::test_play_delivery_is_one_message_with_text_card` | `assert 'Devon music engine 💥' in caption` — caption carries the double-struck header | **A — stale pins (FIXED).** Same cluster. |
| 8 | `test_gapfix_music_engine.TestMusicCard::test_registry_delivery_is_one_message_with_text_card` | `assert 'Devon music engine 💥' in caption` — same | **A — stale pins (FIXED).** Same cluster. |
| 9 | `test_gapfix_music_engine.TestSharedProgressSink::test_music_bytes_already_flow_on_base` | `NoMoralsError: SSRF block: private address 127.0.0.1 in 'http://127.0.0.1:32913/song.wav'` | **G — SSRF loopback seam (×2).** `tools/media.download` → `_download_direct` builds `HttpClient(timeout=600.0, proxy_url=proxy)` with no `allow_private_ips`, so the test's 127.0.0.1 file server is always blocked. The block itself is deliberate; the test's docstring ("CONTROL (passes on base)") is stale. Fixing it means either a knob on `download` or a test-side change — a seam decision, not taken here. |
| 10 | `test_gapfix_music_engine.TestSharedProgressSink::test_music_download_reports_through_shared_sink` | `NoMoralsError: SSRF block: private address 127.0.0.1 in 'http://127.0.0.1:43519/song.wav'` | **G — same seam.** |
| 11 | `test_gapfix_music_engine.TestChartFonts::test_matplotlib_rung_registers_stocked_font` | `ModuleNotFoundError: No module named 'matplotlib'` | **C — env gap.** Same as #1. No installs. |
| 12 | `test_pass91_price_sources_open::test_ohlcv_outcomes_record_per_attempt` | `MarketDataError: all sources failed for BTC/USDT [crypto]: binance: pandas is required for OHLC bars: pip install pandas` | **C — env gap.** pandas is not installed in this cell (`ModuleNotFoundError`). No installs. |
| 13 | `test_pass91_price_sources_open::test_stale_ohlcv_bars_are_recorded_stale` | Same `pandas is required for OHLC bars` error | **C — env gap.** Same as #12. |
| 14 | `test_pass91_price_sources_open::test_health_loop_probes_keyless_with_real_fetches_only` | `assert 7 == 11` — `summary["verified_live"] == len(md.SOURCES)` | **F — health-loop verifier drift (1 test).** Probe `probe_health.py`: 7 of 11 sources verify live under the mocked `_fresh_router`; kraken, coinbase, stooq and yahoo_metals come back `unverifiable` even though the router serves them payloads — the router payloads no longer satisfy the verifier for those four. Stale mock vs production validation; needs a dedicated arbitration probe, not taken here. |
| 15 | `test_pass91_price_sources_open::test_price_sources_tool_surface` | `AssertionError: CapabilityDenied(code='policy.denied', message="actor 'system' lacks 'network'")` | **B — registry capability gate.** Same as #4. |

Clusters by root cause, largest first: **A music-card stale pins
×4** (fixed) · C env gaps ×4 (matplotlib ×2, pandas ×2 — excluded,
no installs) · B registry gate ×2 · G SSRF loopback ×2 · D PIL
flat-series bug ×1 · E ensure_job stale pin ×1 · F health-loop
drift ×1. The largest fixable cluster is A.

## Diagnosis — cluster A (the fix)

The four `TestMusicCard` tests pin a render that does not exist:
a plain header, fullwidth titles, plain artist names, a fullwidth
"audio" fallback. The live render, traced on pristine base (probe
`probe_triage.py`, worktree `nomorals.__file__` asserted), is:

```
✦•┈๑⋅⋯ ⋯⋅๑┈•✦
💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥
✦•┈๑⋅⋯ ⋯⋅๑┈•✦
♪ ℳ𝒾𝒹𝓃𝒾ℊ𝒽𝓉 𝒞𝒾𝓉𝓎 ♫
🎤 ℳ83
(^～^;ゞ ♪
✦•┈๑⋅⋯ ⋯⋅๑┈•✦
```

- `header("Devon music engine") == "𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼"` — the design system's double-struck header (`nomorals/social/chat/design.py:104`).
- `name("Midnight City") == "ℳ𝒾𝒹𝓃𝒾ℊ𝒽𝓉 𝒞𝒾𝓉𝓎"`, `name("M83") == "ℳ83"`, `name("audio") == "𝒶𝓊𝒹𝒾ℴ"` — names in script (`design.py:116`).
- Plain `'Devon music engine 💥'`, plain `'M83'`, fullwidth `'Ｍｉｄｎｉｇｈｔ Ｃｉｔｙ'`, fullwidth `'ａｕｄｉｏ'` are all absent from the card — each pin fails on the form it asserts, not on the shape around it.

Evidence for production being right (the styled render is the
settled contract, pinned by passing suites):

1. `tests/test_gapfix_music_engine_v2.py:41` pins the whole card
   literally — double-struck header, script title, script artist
   (`🎤 ℳ83`) — and `test_caption_is_the_rendered_music_card`
   asserts `render_music_text_card("Midnight City", "M83") ==
   CAPTION` exactly. Both pass.
2. `tests/test_music_card_fix.py` pins `𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼` in captions, stages and edits throughout, and passes.
3. `tests/test_design_system.py:48-49` pins `header("Devon
   music engine") == "𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼"`, and passes.

History cannot arbitrate (test and render both arrive in the
squashed `e6a9545e`), so the call rests on the surrounding code —
and the surrounding code supports the current render on every
side. A production change to make the old pins pass (rendering
the header plain, or fullwidth titles) would break the v2 literal
CAPTION, the music-card-fix pins and the design-system pins.

Classification (slice-186 way): **(b) the tests pin a wrong /
superseded expectation** — production is the right side. The
stale pins are layered: fixing the header pin in the two delivery
tests unmasked a second stale pin each (the fullwidth title in
the caption), and fixing that unmasked a third (the plain
`"Devon music engine"` in `line` — `line` IS the caption, the
styled card + extras, so the plain header never appears in it
either). All three layers are the same cluster and the same root
cause, fixed together.

## Fix

Test-only, `tests/test_gapfix_music_engine.py` (57 insertions /
12 deletions, 1 file):

- **`test_card_is_text_art_with_header_and_fullwidth_title`**:
  header pin → `"💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥"`, title pin →
  `"ℳ𝒾𝒹𝓃𝒾ℊ𝒽𝓉 𝒞𝒾𝓉𝓎"` (script, not fullwidth — "fullwidth"
  in the test's name is stale too, kept so the test id stays
  stable), artist pin → `"ℳ83"`. Kaomoji/divider pins unchanged.
- **`test_card_handles_long_titles_and_empty`**: artist pin →
  the script form `"𝒮ℴ𝓂ℯ 𝒜𝓇𝓉𝒾𝓈𝓉 𝒲𝒾𝓉𝒽 𝒜𝓃 ℰ𝓆𝓊𝒶𝓁𝓁𝓎 ℒℴ𝓃ℊ 𝒩𝒶𝓂ℯ"`,
  fallback pin → `"𝒶𝓊𝒹𝒾ℴ"` (script, not fullwidth), header
  pin → the double-struck form. Ellipsis and length pins
  unchanged.
- **`test_play_delivery_is_one_message_with_text_card`** and
  **`test_registry_delivery_is_one_message_with_text_card`**:
  caption header pin → the double-struck form, caption title
  pin → `"ℳ𝒾𝒹𝓃𝒾ℊ𝒽𝓉 𝒞𝒾𝓉𝓎"`, `line` header pin →
  `"𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼"`. The `"Midnight City" in
  line` pin is unchanged (the plain title survives in the
  caption's extra lines). One-message / audio-kind / no-thumb
  pins unchanged.
- **New negative control**
  `test_card_header_is_double_struck_not_plain`: the card
  carries the double-struck header and script artist, and the
  plain forms are absent (`"Devon music engine 💥" not in
  card`, `"M83" not in card`). If production ever rendered
  plain again, this fails — the re-pin is not vacuous. It adds
  no clock read, so the clock ratchet needs no re-pin.

No production file touched. No limit, cap, or behaviour changed.
No test deleted, no assertion loosened — the re-pinned tests
assert the same number of markers, at the styled forms the
render actually carries.

## Before / after

### Target tests (alone)

| | before (alone) | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|
| `test_card_is_text_art_with_header_and_fullwidth_title` | **0 / 1** (`'Devon music engine 💥' in …`) | **1 / 1** | **1 / 1** | **1 / 1** |
| `test_card_handles_long_titles_and_empty` | **0 / 1** (`'Some Artist …' in …`) | **1 / 1** | **1 / 1** | **1 / 1** |
| `test_play_delivery_is_one_message_with_text_card` | **0 / 1** (`'Devon music engine 💥' in caption`) | **1 / 1** | **1 / 1** | **1 / 1** |
| `test_registry_delivery_is_one_message_with_text_card` | **0 / 1** (`'Devon music engine 💥' in caption`) | **1 / 1** | **1 / 1** | **1 / 1** |
| new negative control `test_card_header_is_double_struck_not_plain` | — (did not exist) | **1 / 1** | **1 / 1** | **1 / 1** |

(Five tests per after-run; all three runs 5/5. The re-pin
proceeded in three layers, each unmasking the next stale pin in
the same tests — header, then fullwidth title, then the plain
header in `line` — the first after-round passed 1/5, the second
3/5, before the final round went 5/5 in all three runs.)

Negative control: the fixed file was copied to scratch, the
base blob restored over the worktree copy via
`git show d33e9e4a:tests/test_gapfix_music_engine.py` (no
stash), the original targets re-run — **all 4 fail again with
the identical assertions** (header pins first). The fixed file
was then restored from the scratch copy; `git diff --stat`
back to exactly the fix (1 file, 57 insertions / 12
deletions). The re-pin is what flips the tests.

### Commerce organ tests (13 files + guard, slice 194/195 list)

| | before (plain) | after (plain) |
|---|---|---|
| collected | 291 | **292** (+1 negative control) |
| passed / failed / skipped | 276 / 15 / 0 (+0 errors) | **281 / 11 / 0 (+0 errors)** |
| failure-set diff | — | **exactly the 4 card tests, fail → pass; no other flip** |

The 11 remaining failures are the triage table's other
clusters, unchanged: camel ×3, gapfix_commerce ×1, SSRF ×2,
matplotlib ×1, pass91 ×4. First after-attempt was killed by a
runtime restart mid-run (partial `commerce_after_plain.txt`
kept as `commerce_after_plain_attempt1_partial.txt`); the set
was re-run whole from scratch once, per the guard, and the
numbers above are from that complete re-run.

### Touched file in full

| File | before | after |
|---|---|---|
| `tests/test_gapfix_music_engine.py` (22 → 23 tests, +1 negative control) | 15 / 7 | **20 / 3** |

The 3 remaining are the triage leftovers in this file (SSRF ×2,
matplotlib ×1).

### Social organ tests (49 files, slice-165 definition)

| | slice 230 after (plain / isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (+0 errors) | **1035 / 2 / 1 (+0 errors)** | **1035 / 2 / 1 (+0 errors)** |
| failure set | G ×2 (`cryptography` missing) | **identical to slice 230's after set** (diff empty apart from the failset header path) | **identical to plain after** and to slice 230's isolated after set |

Plain run: ~17m15s, single attempt, completed cleanly.
Isolated run: ~19m16s, single attempt, completed cleanly.
No test flips in either direction — expected: this slice touches
no production code and no social-set file.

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

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply):

| file | base | after |
|---|---|---|
| `tests/test_gapfix_music_engine.py` | clean | **clean** |

No new ruff finding from this slice.

## Clock ratchet

No clock reads added or removed — the re-pin changes content
assertions and the new control calls `render_music_text_card`
directly — so `tests/test_no_direct_clock.py` needs no re-pin
and was not re-pinned. Its state: **2/2 at base and after**
(slice 229 closed the drift; pinned total unchanged).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s231/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s231/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s231/tmp`.

- Exit code: **0**, single attempt, ~227 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks).
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–230. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s231/doctor.log`.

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
`~/workspace/cap-sweep-scratch/s231/realhome_leaked/`. Final diff
vs the before snapshot: nothing — the real home is exactly as it
was.

## Census

Regen was required: the fix adds a net +7 non-blank,
non-comment lines and +1 test function, so
`tests/test_stale_numbers.py` failed at the first after-check on
`test_test_and_line_counts_in_docs` (expected `53,327`,
docs still said `53,326`). Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py`:
total lines 2,263,861 → **2,263,868** (+7), test
functions 53,326 → **53,327** (+1), test files 2,561, total
files 5,868, `nomorals/` lines 1,472,361, `nomorals/`
files 3,280 — all unchanged. README.md updated in 3
spots and `docs/SUITE_RUNTIME.md` updated (branch
`feat/games-classes-improve-slice231`, same date
2026-12-20) in the same commit; no `.py` file was added
or removed between the final regen and the commit.
`tests/test_stale_numbers.py` **7/7** after regen (it was
7/7 at base too, and failed 6/7 before the regen).

## Leftovers

- The remaining commerce-organ failures, unchanged by this slice
  (**11 failures, 0 errors**): camel ×3 (chart-deterministic
  env gap, PIL flat-series `ZeroDivisionError` production bug,
  ensure_job stale pin), gapfix_commerce ×1 (registry gate),
  SSRF ×2 (loopback seam), matplotlib ×1 (env gap), pass91 ×4
  (pandas ×2 env gap, health-loop verifier drift ×1, registry
  gate ×1). Classifications and evidence in the triage table
  above; the largest remaining fixable cluster is the registry
  gate ×2 (policy question) or the SSRF seam ×2, both needing a
  decision outside a re-pin.
- The remaining social-organ failures, unchanged by this slice:
  **2 failures, 0 errors** — G ×2, `cryptography` missing in
  this cell: `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
  `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`.
  (No installs — do not install `cryptography`.)
- Adjacent, outside both organs: `tests/test_play_delivery_contract.py`
  (not in the commerce or social organ) fails 4 tests alone, 2 of
  which are the same stale plain-header pin (`_LIFESTYLE_LINE`
  expects `💥 Devon music engine 💥` where production renders
  `💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥`, plus script title/artist
  pins) — the same cluster A root cause in another file, left
  for a later slice; the other 2 failures there are unrelated
  (blocked-on-c-report wording, picklist choice).

## Files changed

- `tests/test_gapfix_music_engine.py` — music-card pins
  re-pinned to the styled render (double-struck header, script
  title/artist/fallback) + new double-struck negative control
  (57 insertions / 12 deletions).
- `README.md` — census re-pin, 3 spots (2,263,868 lines;
  53,327 test functions; branch slice231).
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers;
  branch slice231).
- `docs/CAPS_SWEEP_SLICE231.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s231/` —
  `failset.py` (junitxml extractor),
  `social_files.txt` (organ file list), `run_commerce.sh` /
  `run_social.sh` / `run_n9.sh` (repeat runners), `runs/`
  (base checks + commerce before/after — incl. the
  runtime-restart-killed first after-attempt, kept as
  `commerce_after_plain_attempt1_partial.txt` — + target
  before/after ×3 + negctrl + file before/after (music file
  alone) + stale before/after + ratchet after + social plain +
  isolated + neighbours plain + isolated `.txt/.xml`,
  `*_failset.txt` files, triage alone-runs for camel / music /
  pass91 / play-delivery-contract), `ruff/` (base blob +
  base/after outputs), `doctor.log`, `iso_home_after_iso/` +
  `iso_nmhome_after_iso/` (social isolated homes) +
  `iso_home_n9_after_iso/` + `iso_nmhome_n9_after_iso/`
  (neighbours isolated homes), `nm_home_doctor/` +
  `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the moved files),
  `negctrl_fixed_test_gapfix_music_engine.py` (fixed-file
  copy for the negative-control restore),
  `probe_triage.py` / `probe_triage.txt` (card render pins,
  one- vs three-point chart, SOURCES count),
  `probe_chart.py` (single-point chart `ZeroDivisionError`
  mechanism), `probe_health.py` (which 4 sources verify
  unverifiable), `regen_after.txt` (live census numbers),
  `tmp/` (pytest TMPDIR).
