# Caps sweep — slice 157: close the 7 pre-existing environment failures in `test_play_audit_fixes`

## What this slice did

Slice 151 recorded 7 failures in `tests/test_play_audit_fixes.py`
as pre-existing environment failures, identical before/after slices
151–156, and left them untouched. This slice closes all 7, each
diagnosed with evidence before any edit — and they do NOT share one
root cause. There are two, and one of them corrects slice 151's
recorded mechanism for Group B:

- **Group A — live Audiomack in the chain/sweep tests (4 tests).**
  `_chain_ctx` mocks every chain source except Audiomack (and
  LoadedHitz), so the live Audiomack API answers in this cell and
  wins the chain before the mocked sources; the sweep test's mock
  list has the same two holes. The fix mocks both, in the same seam
  as every other source — the chain tests' contract is about chain
  ordering, not about live Audiomack, and no test now depends on
  the network either way.
- **Group B — stale delivered-line pins in the fall-through /
  single-send tests (3 tests).** Slice 151 recorded these as
  "the download-acceptance verify rejects them (`sent is False`)".
  That mechanism does **not** reproduce at this base: the verify
  returns `ok=True` (unverified) for all three fake paths, `sent
  is True`, and the queue assertions already pass — the only
  failing assert in each test is `out == _SONG_LINE` /
  `_SONG_ONLY_LINE`, because the delivered line is the settled
  designed music card, not the old plain "🎵 Song — A" line. The
  fix re-pins both constants to the card production renders
  (slice-155-T3 shape), at the same strength — full-line equality.
- **No production code changed, no assertion weakened, no test
  skipped, no new test added.** The existing tests already cover
  their contracts end to end; each failed only for the cause
  above. No new test earns its place: the chain ordering is pinned
  by the chain tests themselves, the sweep exclusion by the sweep
  test, and the card design by `test_music_card_fix.py`.
- **One structural note:** adding the two sweep mocks to test 4's
  21-manager `with` chain broke compilation ("too many statically
  nested blocks" — CPython's static nesting limit); the test now
  applies its mocks through an `ExitStack`, same mocks, same
  assertions.

Worktree `~/workspace/nomorals-2.0-gc-s157`, base `366bcceb`
(slice 156 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe — the
venv's editable install points at `~/workspace/nomorals-2.0`, so
every run sets `PYTHONPATH=<worktree>`).
`TMPDIR=~/workspace/cap-sweep-scratch/s157/tmp`.

## Method

1. Read `docs/CAPS_SWEEP_SLICE151.md` (the 7 failures as
   recorded, the file-wide autouse fixture), `docs/CAPS_SWEEP_SLICE155.md`
   (the verdict-on-filename lesson, the `buttons` seam, the
   stale-card-pin shape) and `docs/CAPS_SWEEP_SLICE152.md` (the
   v2-fixture lesson — not needed here: no fix creates fixture
   files), then the 7 failing tests and the production code each
   exercises (`SourceResolver.resolve` / `search_candidates_detailed`
   and the `SOURCE_CHAIN` dispatch, `_play_send_with_fallthrough`,
   `_play_send_in_chat_result`, `DownloadOrchestrator.verify` /
   `accept_artifact` / `full_track_verdict`, `render_music_caption`).
2. Reproduced all 7 at base: each alone (real home) and the full
   file (28 tests: 21 passed / 7 failed, exactly the recorded 7).
3. Probed each root cause separately before deciding which side
   was wrong: the live Audiomack/LoadedHitz searches raw, the
   resolve with the test's mocks vs with Audiomack mocked (probes
   A1–A5), the sweep with the test's mocks vs with Audiomack
   mocked, and the verify verdicts on the three fake paths plus
   the fall-through verbatim with `sent` / full `out` / queue
   printed (probes B1–B3).
4. Fixed per diagnosis, then re-ran everything (each target alone,
   the full file, the 9-file neighbour set before/after, the
   6-file shared-state set before/after, the census gate, ruff,
   doctor).
5. The fixes add a net 26 non-blank non-comment lines, so the
   census moved by exactly that — regenerated with the documented
   one-step `~/workspace/cap-sweep-scratch/s142/regen_census.py`
   and updated README/SUITE_RUNTIME in the same commit; no `.py`
   file was added or removed between the regen and the commit.

## Diagnosis, with probe evidence

### The failures at base (each alone, real home)

```
test_chain_continues_past_boomplay_to_downloadable
    assert out.kind == "openverse"
    AssertionError: assert 'audiomack' == 'openverse'
    tests/test_play_audit_fixes.py:127

test_chain_returns_nondownloadable_when_nothing_downloadable
    assert out.kind == "boomplay"
    AssertionError: assert 'audiomack' == 'boomplay'
    tests/test_play_audit_fixes.py:143

test_chain_prefers_first_nondownloadable
    assert out.kind == "boomplay"
    AssertionError: assert 'audiomack' == 'boomplay'
    tests/test_play_audit_fixes.py:166

test_fallthrough_swaps_queue_to_delivered
    assert out == _SONG_LINE
    AssertionError: assert '✦•┈๑⋅⋯ ⋯⋅๑┈•✦\n💥 𝔻𝔼𝕍𝕆ℕ ...' == '🎵 Song — A\n...'
    tests/test_play_audit_fixes.py:235 (sent is True passed at :234)

test_fallthrough_first_success_leaves_queue
    assert out == _SONG_LINE
    AssertionError: (same card-vs-plain diff)
    tests/test_play_audit_fixes.py:253 (sent is True passed at :252)

test_send_success_keeps_item_in_queue
    assert out == _SONG_ONLY_LINE
    AssertionError: (same card-vs-plain diff)
    tests/test_play_audit_fixes.py:283

test_search_candidates_excludes_nondownloadable
    assert [c.title for c in cands] == ["YT Song"]
    AssertionError: assert ['Balaraba Season 2 song (feat. Sadiq Saleh)',
    'Happy Song', 'Faaja Time Mara Pupo 2026   2027 Latest Mixtape',
    'YT Song'] == ['YT Song']
    tests/test_play_audit_fixes.py:443
```

### The probe table

| Probe | Result |
|---|---|
| Full file, real home (base) | 21 passed / **7 failed** — exactly the recorded 7 (`fullfile_base.txt`, `fullfile_base.xml`) |
| Each of the 7 alone, real home (base) | **FAIL** — same line/assertion as in the full run (`alone_base_*.txt`) |
| A0 mock coverage vs `SOURCE_CHAIN` | `_chain_ctx` mocks 16 of 17 classes; **LoadedHitzSource unmocked**; Audiomack is not in `SOURCE_CHAIN` at all — it is dispatched via `_s_blog_search` in `_resolve_text`, also unmocked |
| A1 raw live search, "boom song" | **AudiomackSource: 5 hits** (e.g. 'Boom Boom   Telugu Song'); LoadedHitzSource: **0 hits** |
| A2 resolve, `_chain_ctx` mocks only | kind=`audiomack`, downloadable=True; attempts stop at `audiomack-search — ok (AudiomackSource search)` — the chain never reaches Boomplay/Openverse |
| A3 resolve, + Audiomack & LoadedHitz mocked to `[]` | kind=`openverse`; boomplay-search and openverse-search both in attempts — test 1's asserts pass |
| A4 sweep, test's mocks only | candidates: 3 audiomack + YT Song; `audiomack-search — ok (8)`; `loadedhitz-search — no results` |
| A5 sweep, + audiomack & loadedhitz mocked to `[]` | candidates == `[YT Song]`; musicbrainz-search ok in attempts — test 4's asserts pass |
| B1 verify on `/tmp/yt.mp3`, `/tmp/sc.mp3`, `/tmp/s.mp3` | **ok=True for all three** — `verify_state=unverified`, "no full-track duration on record to check against" |
| B2 fall-through verbatim (swaps test) | **sent=True**; queue correctly swapped to youtube; `send_file` called with `/tmp/yt.mp3` and the card caption; full `out` is the rendered card |
| B3 `render_music_caption("Song", "A", extra=version_hint)` | **exactly equals** the fall-through `out`; `render_music_caption("Song", "", extra=hint)` equals the single-send `out` |
| `music_card.py` randomness check | **no `random`/`choice`/`shuffle`** — the card is deterministic |
| `git log 53b0a086..366bcceb` on `download_orchestrator.py`, `music_card.py`, `runtime_media.py` | **no changes** — the verify contract is unchanged since before slice 151 |

### Group A — Audiomack genuinely unmocked, live in this cell (test wrong, by omission)

- **What the tests assert** (BUG #2 chain ordering; BUG #7 sweep
  exclusion): with every source empty except the ones the test
  fills in, the chain must continue past non-downloadable Boomplay
  to downloadable Openverse (test 1), return the non-downloadable
  hit only when nothing downloadable exists while still trying
  everything after it (test 2), prefer the first non-downloadable
  hit (test 3), and the sweep must return only downloadable
  candidates (test 4).
- **What actually happens:** the live Audiomack API answers
  "boom song" with 5 real hits (probe A1) and "song" with 8
  (probe A4, `audiomack-search — ok (8)`). Audiomack sits before
  Boomplay in the resolve order and is downloadable, so the chain
  stops there (probe A2: kind=`audiomack`); the sweep returns its
  3 hits ahead of YouTube (probe A4). The mocked chain never
  wins — exactly as slice 151 recorded, and the mock setup proves
  the hole: `_chain_ctx`'s list covers 16 of the 17
  `SOURCE_CHAIN` classes plus Boomplay, but neither
  `AudiomackSource` nor `LoadedHitzSource` is in it, and the
  sweep test mocks every `_X_search_many` except
  `_audiomack_search_many` and `_loadedhitz_search_many`.
- **Why the test is wrong and production is right:** the chain
  ordering itself works — probe A3 shows the same resolve
  landing on Openverse with the full attempt trail once Audiomack
  is mocked, and probe A5 shows the sweep returning exactly
  `[YT Song]`. A live source answering is production working; the
  tests' contract is about ordering among scripted sources, and
  their own docstrings state the rule these mocks violate ("The
  mocked list must cover EVERY source in the resolve chain ...
  an unmocked source runs live"). The existing pattern is
  `test_media_resolver_failures.py:539` (AudiomackSource replaced
  by a fake) and `test_play_wrong_artist.py:275` (Audiomack
  stubbed through `_s_blog_search`) — this slice extends the
  file's own mock-everything pattern, it does not invent one.
  No live-gated skip is needed: nothing in these tests' contracts
  requires a live source, and after the fix no test depends on
  the network either way (the live leg is mocked to `[]`, not
  skipped).
- **LoadedHitz, mocked too, on the same evidence:** its site
  answers nothing in this cell today (0 hits raw, "no results"
  in the sweep), which is the only reason it does not win the
  chain the same way — it is the same unmocked hole the helper's
  docstring warns about, and the day it answers it would fail
  these tests identically. Mocking it closes the hole at the
  cause rather than leaving a known latent one.
- **The fix** (test, `tests/test_play_audit_fixes.py`):
  `AudiomackSource` and `LoadedHitzSource` join `_chain_ctx`'s
  mocked tuple (docstring extended to record both), and
  `_audiomack_search_many` / `_loadedhitz_search_many` join
  test 4's mock set. No assertion changed; the chain and sweep
  assertions are identical.

### Group B — the recorded mechanism does not reproduce; the pins are stale (test wrong)

- **What the tests assert** (BUG #3 queue swap; BUG #4 queue
  keep): a fall-through that lands the YouTube copy swaps the
  queued SoundCloud row for it (test 5), a first-try success
  leaves the queue alone (test 6), and a successful single-send
  keeps the item queued (test 7) — each also asserting the
  delivered line equals `_SONG_LINE` / `_SONG_ONLY_LINE`.
- **What actually happens:** probe B1 — `DownloadOrchestrator().verify`
  on `/tmp/yt.mp3`, `/tmp/sc.mp3` and `/tmp/s.mp3` returns
  `ok=True` for all three (`unverified`, "no full-track duration
  on record to check against"). That is the documented contract
  in `_accept_song`: "A path that is not on disk at all is judged
  by the verdict alone (the download step already vouched that it
  landed...)"; the one-word stems (`yt`, `sc`, `s`) are absence
  of evidence, not a different track (the slice-155 `lucid.mp3`
  shape). Probe B2 — the fall-through verbatim: `sent=True`,
  the queue is correctly swapped to the YouTube row, and
  `send_file` is called with the card caption. The `sent is
  True` asserts at `:234`/`:252` pass; the failures are at
  `:235`/`:253`/`:283`, the `out ==` pins. Probe B3 —
  `render_music_caption("Song", "A", extra=version_hint)`
  reproduces the fall-through `out` exactly, and the
  artist-less form reproduces the single-send `out`.
- **Why slice 151's mechanism is not what fails here:** slice
  151 recorded these as "the download-acceptance verify rejects
  them (`sent is False`)". At this base, alone and in the full
  file, `sent is True` and the queue assertions pass — the
  verify does not reject, and `git log` shows the verify, the
  card, and the send paths are unchanged between slice 151's
  base (`53b0a086`) and this base (`366bcceb`), with the
  "not on disk" verdict-alone branch predating slice 151. What
  fails, then and now in the evidence available, is the pin:
  the delivered line is the settled designed music card
  (double-struck `𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼` header, script
  `𝒮ℴ𝓃ℊ` title, version hint, `Powered by peacethefirst`
  footer), and `_SONG_LINE` still pinned the old plain
  "🎵 Song — A" line. The card is deterministic (no randomness
  in `music_card.py`), so the literal pin is stable.
- **Why production is right:** the card is the settled design
  (owner correction 2026-11-30, `music_card.py` docstring,
  pinned across the suite in `tests/test_music_card_fix.py`),
  and both send paths return `render_music_caption(...)` as the
  delivered line — the fall-through at `runtime_media.py:8045`
  and the single-send at `:5015`. Creating real fixture mp3s
  would change nothing about the outcome (the verify would
  still be unverified, `ok=True`) — the missing file is not the
  cause, so no fixture file is created.
- **The fix** (test, `tests/test_play_audit_fixes.py`):
  `_SONG_LINE` and `_SONG_ONLY_LINE` re-pinned to the exact card
  production renders, with a comment naming the settled forms
  and where they are pinned. No assertion is weakened: the tests
  still assert the exact delivered line, in the exact form
  production renders (slice-104/145/155-T3 shape).

### The `ExitStack` restructure (test 4)

Appending the two sweep mocks to test 4's single `with` chain
(21 managers) broke compilation with `SyntaxError: too many
statically nested blocks` — CPython's static nesting limit. The
test now applies the same 21 mocks through an `ExitStack` (empty
legs in a tuple loop, then the MusicBrainz/YouTube mocks), with a
comment recording why. Same mocks, same call, same assertions.

## Before / after

### Target tests (each alone, real home)

| Test | before (base `366bcceb`) | after |
|---|---|---|
| `test_chain_continues_past_boomplay_to_downloadable` | **FAIL** `:127`, `'audiomack' == 'openverse'` | **PASS** |
| `test_chain_returns_nondownloadable_when_nothing_downloadable` | **FAIL** `:143`, `'audiomack' == 'boomplay'` | **PASS** |
| `test_chain_prefers_first_nondownloadable` | **FAIL** `:166`, `'audiomack' == 'boomplay'` | **PASS** |
| `test_fallthrough_swaps_queue_to_delivered` | **FAIL** `:235`, card vs plain `_SONG_LINE` | **PASS** |
| `test_fallthrough_first_success_leaves_queue` | **FAIL** `:253`, card vs plain `_SONG_LINE` | **PASS** |
| `test_send_success_keeps_item_in_queue` | **FAIL** `:283`, card vs plain `_SONG_ONLY_LINE` | **PASS** |
| `test_search_candidates_excludes_nondownloadable` | **FAIL** `:443`, 3 live Audiomack candidates + YT Song | **PASS** |

### Its file (`tests/test_play_audit_fixes.py`, 28 tests)

| | before | after |
|---|---|---|
| real home | 21 passed / **7 failed** / 0 skipped (`fullfile_base.xml`) | **28 passed / 0 failed** / 0 skipped (`fullfile_after.xml`) |

The 7 together in the file's full run after the fix: all 7 pass.
`test_pick_failed_download_keeps_list` (slice 151's fix) stays
green in the full-file run both sides.

### Neighbours (9 files, 249 tests)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py` — the slice 136–156 set. Before run in
a `git archive` extraction of base (`base-wt/`); after run in the
worktree. Each side with a fresh scratch `NM_HOME`.

| | before | after |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | **248 / 0 / 1** | **248 / 0 / 1** |

Identical. The skip is `test_9_boomplay_search_live` (http_403),
both sides. (Before run 227 s, after run 188 s.)

**Restart note:** the first after-run of this set was killed
mid-run by a VM/runtime restart (no `neigh_after.xml` written,
no partial result reported); the whole verification was re-run
from scratch afterwards and the numbers above are from that
complete re-run.

### Neighbouring shared-state files (6 files, 120 tests)

The files that also read/write the download-failure memory
(`tests/test_downloader.py`, `tests/test_downloader_failures.py`,
`tests/test_download_kit_failures.py`,
`tests/test_downloads_pass53.py`,
`tests/test_d17p3_proxy_adoption.py`,
`tests/test_d17p4_acceptance.py`) — before in the base
extraction, after in the worktree. (Slice 154's 99/0/0 was the
5-file set without `test_download_kit_failures.py` and
`test_downloads_pass53.py`; this slice ran the 6-file set the
task names.)

| | before | after |
|---|---|---|
| collected | 120 | 120 |
| passed / failed / skipped | **120 / 0 / 0** | **120 / 0 / 0** |

Identical. (Before run 88 s, after run 89 s; re-run from scratch
with the neighbours after the same restart.)

### Census gate

| | before | after |
|---|---|---|
| `tests/test_stale_numbers.py` (7 tests) | **1 failed** — the fixes add a net 26 lines, the pinned count was stale (`stale_before_regen.txt`) | **7 passed** after the one-step regen (`stale_after.txt`) |

Only the total-line count moved (2,259,268 → 2,259,294: net
+26 non-blank non-comment lines in
`tests/test_play_audit_fixes.py` — 54 added, 28 removed). Test
functions, test files, total files, `nomorals/` lines all
unchanged. README.md ("What's built" line, "Honest status"
paragraph, Development comment) and `docs/SUITE_RUNTIME.md`
("Current measured shape") updated in the same commit; branch
strings moved to `feat/games-classes-improve-slice157`. No `.py`
file was added or removed between the regen and the commit.

### Ruff

| | before | after |
|---|---|---|
| `tests/test_play_audit_fixes.py` | 1 error | **1 error** |

The 1 after-error is the identical pre-existing `I001`
(unsorted import block in `_chain_ctx`), only shifted +36 lines
(`:93` → `:129`) from the docstring/mock additions. No new
finding on any line this slice changed.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s157/nm_home`), run from inside
the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s157/tmp`.

- Exit code: **0**, single attempt, 246 s (4m6s), captured directly
  from the foreground run.
- Output: health report, no tracebacks. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 76.3GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs not built — pure-Python fallbacks; frida/gdb not
  provisioned on this machine yet (provision on demand).
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s157/logs/doctor.log`.

## Leftovers

- None from this slice's scope: all 7 recorded failures are
  closed, and the file is 28/0/0.
- The slice-151 Group B mechanism ("verify rejects them, `sent
  is False`") is corrected above with probe evidence — it does
  not reproduce at this base. What slice 151's runs actually saw
  is not pinned (the verify contract is unchanged since before
  slice 151, so the `sent is False` reading may have been a
  misread of the same `out ==` failure, or a state-dependent
  run); the fix here addresses what the tests demonstrably fail
  on now, and the file is green.
- Live-box proof (Telegram/WhatsApp taps, user's Windows box) is
  not claimed — this VM only.

## Scratch

`~/workspace/cap-sweep-scratch/s157/`: `logs/` (baselines,
probes, order runs, neighbours/shared-state before+after XML,
ruff, doctor log, regen output), `nm_home/` (doctor home),
`nm_home_neigh_before/` / `nm_home_neigh_after/` /
`nm_home_shared_before/` / `nm_home_shared_after/` (neighbour
and shared-state homes), `tmp/` (pytest TMPDIR), `base-wt/`
(`git archive` extraction of base `366bcceb` for the
before-runs), `probe_groupA.py` / `probe_groupB.py` (the
diagnosis probes), `probe_home/` (probe `NM_HOME`). Nothing in
scratch is committed.
