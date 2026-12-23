# tui — the terminal UI department

Pure state/layout model (`model.py`, no curses import, unit-tested)
plus a specialist bench — `textwidth.py` (cell measurement),
`session.py` (durable snapshot/transcript), `themes.py`,
`keybindings.py`, `recovery.py` (retry/watchdog/frame budget) —
a thin curses driver (`app.py`) and the corporation organ
(`department.py`: specialists, lanes, metrics, learning, QA,
standalone proof).

## Surface
- `from nomorals.tui import run, TuiApp, TuiState, render, health,
  qa_self_check, self_proof, metrics, learning_stats`
- CLI / standalone: `python -m nomorals.tui
  [demo|doctor|health|json|metrics|learning|specialists|themes]`;
  `nm tui` launches the live terminal.

## Speed / lanes
Owner input lane never waits behind a submit: submits run on tracked
parallel lanes (`NM_TUI_SUBMIT_WORKERS`, 0 = unlimited), busy is a
refcount over the current generation, and Cancel retires the
generation so stale completions cannot touch status/busy/errors.
Rendering is windowed over a per-line wrapped-row cache — a
2000-line scrollback costs the same frame as a short one — and the
driver repaints only changed rows. Layout is display-width correct
(CJK/emoji/combining). Capability never shrinks with profile; only
lane width adapts (`NM_TUI_WORKERS` owner override, unlimited).

## State / recovery
Durable session store (`session.py`): schema-versioned atomic
snapshot (scrollback, buffer, history, settings), v0 migration,
corrupt quarantine + recovery, transcript export/search. History
also persists atomically (tmp + fsync + replace) on every submit,
not only at clean exit; load tolerates corrupt bytes. History
navigation restores the in-progress draft. Scrollback / history
ceilings are owner caps (`NM_TUI_MAX_LINES`, `NM_TUI_MAX_HISTORY`,
0 = unlimited). `follow_output=False` keeps new output from
yanking the owner's scroll position. Submit watchdog names stuck
lanes; frame budget measures render cost; dispatch failures clean
up inflight/busy and are named, never leaked.

## Learning
Submit outcomes, owner cancels (denied access path, never failure),
and history-save failures record into
`core.department_learning.record_outcome("tui", ...)` under true
labels; `learning_stats()` consumes stats + evolution targets.
Fail-open: learning never breaks the terminal. Truly free: nothing
here gates or filters the owner.
