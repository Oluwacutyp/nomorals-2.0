# Caps sweep — slice 155: the 3 pre-existing failures in the other `media_download` tool callers

## What this slice did

Slice 154 ran the other `media_download` tool callers
(`tests/test_social_download_unified.py`,
`tests/test_gapfix_mdundo_demoted.py`, `tests/test_play_send.py`,
54 tests) as a regression check for its F1 production fix and
recorded 51 passed / 3 failed, identical before/after — the 3
failure names: `test_gated_tiebreak_mp3pm_before_mdundo`,
`test_local_write_failure_does_not_condemn_kind`,
`test_play_send_in_chat_success`. This slice closes all 3, each
diagnosed with evidence before any edit — and they do NOT share
one root cause:

- **T1 — `test_gated_tiebreak_mp3pm_before_mdundo`
  (`tests/test_gapfix_mdundo_demoted.py`) — the test's fixture
  was wrong, twice over.** The mock engine returns a landed path
  (`/tmp/mobb-deep.mp3`) whose name the arrival verification
  correctly rejects — the file's tags name a different track
  ("mobb-deep — not armed and dangerous") — and the file's fake
  gateway lacks the `buttons` seam the send path now passes.
  The tiebreak ordering itself already works (the first attempt
  is mp3pm even on the failing run). The fix renames the mock's
  path to the requested track (as a real mp3.pm download lands)
  and adds `buttons=None` to the fake's `send_file`.
- **T2 — `test_local_write_failure_does_not_condemn_kind`
  (`tests/test_gapfix_mdundo_demoted.py`) — the fake was wrong.**
  Production is right: the local write failure does not condemn
  the kind, and the second mdundo copy is tried and lands. The
  send then dies only because the file's `_FakeGateway.send_file`
  does not accept the `buttons` kwarg the real gateway takes.
  The fix is the same one-line fake-surface completion as T1's
  second half (slice-153 shape).
- **T3 — `test_play_send_in_chat_success`
  (`tests/test_play_send.py`) — the test's pins were stale, twice
  over.** It asserts the plain header `"Devon music engine 💥"`
  and the fullwidth title `"Ｔｅｓｔ Ｔｒａｃｋ"`, but the settled
  design renders the header double-struck
  (`𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼`) and names in script
  (`𝒯ℯ𝓈𝓉 𝒯𝓇𝒶𝒸𝓀`) — pinned the same way in
  `tests/test_music_card_fix.py`. The fix re-pins both
  assertions to the settled design at the same strength
  (slice-104/145 shape).
- **No assertion weakened, no test skipped, no new test added.**
  No production code changed. The existing tests already cover
  their contracts end to end; each failed only for the cause
  above. No new test earns its place: the verdict-on-filename
  behaviour is pinned in the library tests, the `buttons` seam
  is the real gateway's signature, and the card design is pinned
  in `test_music_card_fix.py`.

Worktree `~/workspace/nomorals-2.0-gc-s155`, base `70eec800`
(slice 154 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe — the
venv's editable install points at `~/workspace/nomorals-2.0`, so
every run sets `PYTHONPATH=<worktree>`).
`TMPDIR=~/workspace/cap-sweep-scratch/s155/tmp`.

## Method

1. Read `docs/CAPS_SWEEP_SLICE154.md` (the 3 failure names as
   recorded, the F1 production fix), `docs/CAPS_SWEEP_SLICE151.md`
   and `docs/CAPS_SWEEP_SLICE152.md` (the durable-store isolation
   pattern), then the three failing tests and the production code
   each exercises (`_play_send_with_fallthrough`,
   `_play_send_in_chat`, `DownloadOrchestrator.verify`,
   `accept_artifact`, `full_track_verdict`, `read_metadata`,
   `render_music_text_card`, the real gateway's `send_file`).
2. Reproduced all 3 at base: the 3-file set (51 passed / 3
   failed) and each failing test alone.
3. Probed each root cause separately before deciding which side
   was wrong: the verdict on the mock's path vs a matching path
   (probe P1), the fallthrough end to end with a
   buttons-accepting gateway (probes P1d/P1e/P2), and the card
   header/title as production renders them (probe P3).
4. Fixed per diagnosis, then re-ran everything (each target
   alone, the 3-file set in three orders, the 9-file neighbour
   set before/after, the census gate, ruff, doctor).
5. The fixes add 1 non-blank non-comment line, so the census
   moved by exactly that — regenerated with the documented
   one-step `~/workspace/cap-sweep-scratch/s142/regen_census.py`
   and updated README/SUITE_RUNTIME in the same commit; no `.py`
   file was added or removed between the regen and the commit.

## Diagnosis, with probe evidence

### The failures at base (3-file set, 54 tests)

```
TestPicklistTiebreak.test_gated_tiebreak_mp3pm_before_mdundo
    self.assertTrue(sent, out)
    AssertionError: False is not true : couldn't download
    “Armed And Dangerous” from any source. 2 matches blocked.
    ... the file's tags name a different track (mobb-deep) — not
    armed and dangerous ...
    tests/test_gapfix_mdundo_demoted.py:319

TestPicklistTiebreak.test_local_write_failure_does_not_condemn_kind
    self.assertTrue(sent, out)
    AssertionError: False is not true : had the file but couldn't
    send it: _FakeGateway.send_file() got an unexpected keyword
    argument 'buttons' (it's saved on the server at /tmp/lucid.mp3)
    tests/test_gapfix_mdundo_demoted.py:339

ChatSendTests.test_play_send_in_chat_success
    self.assertIn("Devon music engine 💥", result)
    AssertionError: 'Devon music engine 💥' not found in
    '✦•┈๑⋅⋯ ⋯⋅๑┈•✦\n💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥\n...♪ 𝒯ℯ𝓈𝓉 𝒯𝓇𝒶𝒸𝓀 ♫\n...'
    tests/test_play_send.py:174
```

### The probe table

| Probe | Result |
|---|---|
| 3 files, real home (base) | 51 passed / **3 failed** — exactly the recorded 3 (`callers_base.txt`) |
| T1 alone, real home (base) | **FAIL** at `:319` |
| T2 alone, real home (base) | **FAIL** at `:339` |
| T3 alone, real home (base) | **FAIL** at `:174` |
| P1a verdict on `/tmp/mobb-deep.mp3` | `('rejected', "the file's tags name a different track (mobb-deep) — not armed and dangerous")` |
| P1b verdict on `/tmp/armed-and-dangerous.mp3` | `('unverified', 'no full-track duration on record to check against')` — not rejected |
| P1c verdict on `/tmp/lucid.mp3` | `('unverified', ...)` — the one-word stem is absence of evidence, not a different track |
| P1d tiebreak, renamed path + buttons gateway | **sent=True, first_kind=mp3pm** |
| P1e tiebreak, original path + buttons gateway | sent=False, **first_kind=mp3pm**, 2 calls — the sort already breaks the tie; only the verdict blocks the send |
| P2 local-write + buttons gateway only | **sent=True, calls=2, second_kind=mdundo** |
| P3 card header as rendered | `💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥`; plain `'Devon music engine'` in card: **False**; double-struck in card: **True** |
| Probe self-poisoning (caught mid-probe) | P1e's rejected verify recorded `wrong_file` for the shared mdundo URL in the probe's own home, so the next probe section saw 0 download calls until the memory was cleared — the same durable-memory mechanism slices 151/152/154 document, reproduced here by accident and cleared before re-running (`probe_diag.txt`) |

### Slice 154's F1 is not implicated — proven, not assumed

- F1's diff (`git show 70eec800 -- nomorals/tools/media.py`) is
  confined to the `media_download` tool's raise: it rebuilds the
  stage summary from what the service preserves. None of the 3
  tracebacks passes through `nomorals/tools/media.py` at all —
  they run through `runtime_media.py` →
  `download_orchestrator.py` / `library.py` / `music_card.py`.
  The failing tests never call the tool's failure raise (the
  mdundo file imports `media_download` only for its mkdir-retry
  tests, which pass).
- Slice 154's own before/after table for these files is 51/3/0
  on both sides of the F1 fix, with the same 3 names — the F1
  change moved nothing here.

### T1 — the mock's path contradicts the track it claims to be (test wrong, twice)

- **The test asserts** (gated tiebreak): with both candidates
  confidently matching at the same score and mdundo arriving
  first, the chain order breaks the tie toward mp3.pm — the
  first download attempt is `mp3pm` and the file is sent.
- **What actually happens:** the sort works — probe P1e shows
  the first attempt IS mp3pm and both candidates are attempted.
  Each attempt's mock download returns
  `{"ok": True, "path": "/tmp/mobb-deep.mp3"}`. The fallthrough
  verifies every arrival via `DownloadOrchestrator.verify` →
  `accept_artifact` → `full_track_verdict`, which reads metadata
  for the landed file. The file does not exist, so
  `read_metadata` falls back to the file name as the title
  ("mobb-deep"); `_tag_evidence` counts it as evidence (two
  informative words) and it does not match "armed and
  dangerous", so the verdict rejects both copies and nothing is
  sent.
- **Why production is right and the fixture is wrong:** the
  verdict is doing exactly what its contract pins — a file whose
  tags name a different track is a failed download, and
  `accept_artifact`'s docstring says the song contract is
  "verdict-first ... it judges from metadata even where the
  byte-level probes cannot run". A real mp3.pm download of this
  track lands with the track in the filename, not the bare
  artist slug. The mock's path is the only thing contradicting
  the requested track. Weakening the verdict (e.g. skipping tag
  evidence for files that do not exist) would trade a real
  user-facing protection — never serving a wrong file as the
  requested track — for a fixture that names its file after the
  wrong thing.
- **The second blocker:** even with a matching path, the send
  would die at the fake gateway — probe P1d only passes with a
  buttons-accepting gateway, and T2's base failure shows the
  same `send_file() got an unexpected keyword argument
  'buttons'` on the identical fake. So T1 needs both halves of
  the fix.
- **The fix** (test, `tests/test_gapfix_mdundo_demoted.py`):
  the mock's landed path becomes
  `/tmp/armed-and-dangerous.mp3` (and the `gateway.files[0]`
  assertion follows the path), with a comment recording why the
  path must name the requested track; and `_FakeGateway.send_file`
  gains `buttons=None`. No assertion's strength changed — the
  tiebreak assertions (`sent`, first kind `mp3pm`, delivered
  file) are identical.

### T2 — the fake gateway lacks the `buttons` seam (test wrong)

- **The test asserts** (rule 3b): a local write failure on the
  Bulldog copy must not condemn the mdundo kind, so the Lucid
  Vybz copy (same kind) is still tried and sent.
- **What actually happens:** the first download fails with the
  screenshot's `WRITE_ENOENT`; the kind is not condemned; the
  second download lands `/tmp/lucid.mp3` (probe P1c: the
  one-word stem is absence of evidence, so the verdict does not
  reject it); the send then raises `TypeError` inside the
  fallthrough, which reports "had the file but couldn't send
  it: _FakeGateway.send_file() got an unexpected keyword
  argument 'buttons'".
- **Why production is right:** probe P2 — the test verbatim
  with only a buttons-accepting gateway — passes end to end:
  `sent=True`, 2 download calls, second kind `mdundo`. The
  local-write classification (`local_error`, not in
  `SOURCE_DEAD_KINDS`) and the no-condemn behaviour are both
  working; they are also pinned by the file's own
  `TestLocalWriteClassification` tests, which pass. The
  `buttons` kwarg is a real seam: the fallthrough passes the
  version keyboard only when one exists
  (`runtime_media.py`: "The buttons kwarg is passed ONLY when a
  keyboard exists"), and the real gateway's `send_file` takes
  `buttons: list[list[tuple[str, str]]] | None = None`
  (`nomorals/social/chat/gateway.py:1692`). The file's fake
  simply never grew the parameter (slice-153 shape).
- **The fix** (test, `tests/test_gapfix_mdundo_demoted.py`):
  `_FakeGateway.send_file(..., buttons=None)`, accepting and
  ignoring it like the real gateway's default; the recorded
  `files` tuple shape is unchanged, so no other assertion in
  the file moves. This one edit also supplies T1's second half.

### T3 — the card pins are stale against the settled design (test wrong)

- **The test asserts** (in-chat success): the delivered line is
  the designed card — starting with `✦`, containing the header,
  the title, the footer, the version hint — with no "sent"
  receipt.
- **What actually happens:** the card renders, and everything
  passes except the two style pins. The header line is
  `💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥` and the title line is
  `♪ 𝒯ℯ𝓈𝓉 𝒯𝓇𝒶𝒸𝓀 ♫`. The first failing assertion is the
  header (`:174`); fixing only it exposes the second, the
  fullwidth title (`:180`), which fails the same way.
- **Why the test is wrong and production is right:** the design
  system settled both forms after this test was written.
  `nomorals/media/music_card.py`'s docstring: "the header is
  the settled double-struck header, the title and artist are
  names in script". `social.chat.design.header` uppercases +
  double-strikes (`ARENA` → `𝔸ℝ𝔼ℕ𝔸`); `name` renders in
  script. The plain `"Devon music engine"` string appears
  nowhere in a rendered card — `BRAND_LINE` is only the raw
  constant, always passed through `header()`. The settled
  forms are pinned across the suite in
  `tests/test_music_card_fix.py` (10 double-struck-header
  assertions, script names throughout, e.g.
  `🎤 𝒯ℬ𝒜𝒩𝒦𝒵𝒵`). The test's own comment ("header + fullwidth
  title + footer") describes the one-card fix's composition,
  not the current design.
- **The fix** (test, `tests/test_play_send.py`): re-pin both
  assertions at the same strength —
  `"𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼"` and
  `"𝒯ℯ𝓈𝓉 𝒯𝓇𝒶𝒸𝓀"` — with comments naming the settled forms
  and where they are pinned. No assertion is weakened: the
  test still asserts the exact header and the exact title, in
  the exact forms production renders.

## Before / after

### Target tests (each alone, real home)

| Test | before (base `70eec800`) | after |
|---|---|---|
| T1 `test_gated_tiebreak_mp3pm_before_mdundo` | **FAIL** `:319`, tags name a different track (mobb-deep) | **PASS** |
| T2 `test_local_write_failure_does_not_condemn_kind` | **FAIL** `:339`, `send_file() got an unexpected keyword argument 'buttons'` | **PASS** |
| T3 `test_play_send_in_chat_success` | **FAIL** `:174` then `:180`, plain header / fullwidth title | **PASS** |

### The three caller files (54 tests)

| | before (base `70eec800`) | after |
|---|---|---|
| in order `social, gapfix, play_send` | 51 passed / **3 failed** / 0 skipped (`callers_base.txt`, `callers_base.xml`) | **54 passed / 0 failed** / 0 skipped (`callers_after.txt`, `callers_after.xml`) |
| reversed order `play_send, gapfix, social` | — (not run at base) | **54 passed / 0 failed** / 0 skipped (`callers_after_reversed.xml`) |
| third order `play_send, social, gapfix` | — | **54 passed / 0 failed** / 0 skipped (`callers_after_order3.txt`) |

The files' other results are identical: the same 51 tests pass
both sides, and no other test in any of the three files moved.

### Neighbours (9 files, 249 tests)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py` — the slice 136–154 set. Before run in
a `git archive` extraction of base (`base-wt/`); after run in the
worktree. Each side with a fresh scratch `NM_HOME`.

| | before | after |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | **248 / 0 / 1** | **248 / 0 / 1** |

Identical. (Before run 210 s, after run 194 s.)

### Census gate

| | before | after |
|---|---|---|
| `tests/test_stale_numbers.py` (7 tests) | **1 failed** — the fixes add 1 line, the pinned count was stale | **7 passed** after the one-step regen (`stale_numbers_after.txt`) |

Only the total-line count moved (2,259,244 → 2,259,245: the
`buttons=None` parameter line; the comment lines and the
re-pinned assertions are net-zero or non-counted). Test
functions, test files, total files, `nomorals/` files and lines
all unchanged. README.md ("What's built" line, "Honest status"
paragraph, Development comment) and `docs/SUITE_RUNTIME.md`
("Current measured shape") updated in the same commit; branch
strings moved to `feat/games-classes-improve-slice155`. No `.py`
file was added or removed between the regen and the commit.

### Ruff

| | before | after |
|---|---|---|
| touched files (`tests/test_gapfix_mdundo_demoted.py`, `tests/test_play_send.py`) | 1 error | **1 error** |

The 1 after-error is the identical pre-existing `I001`
(unsorted import block in `SignatureTests` in
`test_play_send.py`), only shifted +8 lines (`:230` → `:238`)
from the re-pin comments. No new finding on any line this slice
changed.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s155/nm_home`), run from inside
the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s155/tmp`.

- Exit code: **0**, single attempt, 254 s (4m14s), captured directly
  from the foreground run.
- Output: health report, no tracebacks. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok).
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs not built — pure-Python fallbacks; yt-dlp / torch /
  transformers not installed (documented fallbacks).
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s155/logs/doctor.log`.

## Leftovers

- None from this slice's scope: all 3 recorded failures are
  closed, and the 3-file set is 54/0/0 in three orders.
- The probe self-poisoning note (see probe table): the durable
  failure memory still lets one test's recorded `wrong_file`
  refuse another test's download of the same URL in the same
  process — the mdundo file's autouse fixture already isolates
  it per test, and the probe's own cross-section pollution was
  cleared, not papered over.
- Live-box proof (Telegram/WhatsApp taps, user's Windows box) is
  not claimed — this VM only.

## Scratch

`~/workspace/cap-sweep-scratch/s155/`: `logs/` (baselines,
probes, order runs, neighbours before+after XML, ruff, doctor
log, regen output), `nm_home/` (doctor home), `tmp/` (pytest
TMPDIR), `base-wt/` (`git archive` extraction of base `70eec800`
for the before-runs), `probe_diag.py` (the P1/P2/P3 diagnosis
probes). Nothing in scratch is committed.
