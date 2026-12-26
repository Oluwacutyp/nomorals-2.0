# TUI department — complete corporation

The terminal UI (`nomorals/tui/`) is the universal terminal
surface as a complete corporation: every sub-department a
big-team operation has around its specialists, composed into the
one system.

## Specialists (one module per sub-department)

- **model** (`model.py`) — pure state/layout, no curses import:
  scrollback, readline-style editing (kill ring, yank-pop, undo,
  transpose), fuzzy command palette, history search, scrollback
  search, markdown rendering, windowed render over a per-line
  wrapped-row cache. History navigation stashes the in-progress
  draft and restores it; long input lines window around the
  cursor; scroll clamps to content.
- **textwidth** (`textwidth.py`) — display-width layout: CJK/emoji
  wide chars, combining marks, ZWJ sequences, ANSI escapes,
  control characters and tab stops all measure correctly.
- **session** (`session.py`) — durable store: schema-versioned
  atomic session snapshot (scrollback, buffer/cursor, history,
  settings), v0 migration, corrupt-snapshot quarantine +
  recovery, transcript export (plain/markdown) and search.
- **themes** (`themes.py`) — owner theme registry with validation
  and terminal-bounds-checked colour resolution; an explicitly
  empty owner theme is respected.
- **keybindings** (`keybindings.py`) — human notation
  (`ctrl-p`, `F1`, `up`) parsing, owner merge (empty map
  respected), conflict detection, help export.
- **recovery** (`recovery.py`) — retry with capped backoff,
  submit watchdog naming stuck lanes, frame-budget monitor.
- **app** (`app.py`) — thin curses driver: tracked parallel
  submit lanes (owner input lane never waits behind a submit,
  cancel retires a generation, busy refcount), dispatch-failure
  cleanup (inflight/busy never leak), resize repaint, colour-pair
  bounds, pool shutdown on close.
- **department** (`department.py`) — the corporation: specialists
  registry, parallel batch lanes (profile-aware sizing, owner
  override unlimited, capability invariant), metrics/health,
  department learning (success and failure, true labels; owner
  cancel = denied, never failure), QA and standalone proof.

## Standalone

`python -m nomorals.tui
[demo|doctor|health|json|metrics|learning|specialists|themes]`
— isolated proof (parallel render batch, cold-vs-warm frame
timing over a 2000-line scrollback, QA gate) with no credentials
or network. `nm tui` launches the live terminal.

## Speed and sovereignty

Owner input never waits behind a submit; rendering is windowed
and cache-backed so a 2000-line scrollback costs the same frame
as a short one; only changed rows repaint. Lane width:
explicit `workers=` > `NM_TUI_WORKERS` owner override >
profile-aware runtime tune; `0` = unlimited lanes sized to the
work; submit lanes via `NM_TUI_SUBMIT_WORKERS` (0 = unlimited).
Capability never shrinks with the profile — only width adapts.
Scrollback/history ceilings are owner caps (`NM_TUI_MAX_LINES`,
`NM_TUI_MAX_HISTORY`, 0 = unlimited). Nothing here gates or
filters the owner.

Tests: `tests/test_tui.py`, `tests/test_tui_sweep.py`,
`tests/test_tui_app_failures.py`, `tests/test_wave14_tui.py`.

## Parity surface (wave 274)

`GET/POST /v1/devon/tui`, `python -m nomorals.tui <action>`
(legacy demo/doctor/health/json/metrics/learning/specialists/
themes preserved), `nm tui <action>` (bare `nm tui` still
launches the live terminal) and the existing `tui_department`
brain tool (reads only; writes named, never faked) delegate to
`nomorals.tui.query` — catalog reads paged and create-nothing
(counts only, no session opened), session content and writes
POST-only behind tenant+owner, garbage/`"false"`/bare-string/
falsy-zero types named (latency_ms 0 honoured, workers 0 =
sized to the work, history/lines never char-split), absolute
path/tenant/filter identity stripped, missing session
(`<home>/tui/session.json`, the parity store named in the query
module) reads empty labelled missing and reads create nothing,
symlinked/corrupt session refused/unavailable for writes and
never emptied or overwritten (scoped `store` names the
damage), theme registry process-local named not persisted.

Tests: `tests/test_tui_query.py` (wave 274) plus the tui
department/session/themes suites.
