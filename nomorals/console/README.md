# Console department

Complete corporation around the terminal surface (palette, themes,
dashboard, commands, discovery, godconsole, cockpit, alerts, widgets).

- **Pipeline**: GodConsole commands dispatch to reserved
  owner-interactive lanes (bounded grace, slow commands finish in
  background — the UI never freezes behind a command); bounded
  priority `EventBuffer` (owner events never dropped);
  `department.render_panels` / `render_views_many` /
  `run_commands_many` / `search_many` / `complete_many`.
- **Learning**: every command/panel/QA outcome records into
  `core.department_learning` (command text never recorded).
- **Owner override**: `NM_CONSOLE_WORKERS` (`0` = unlimited),
  `NM_CONSOLE_COMMAND_GRACE_MS`, `NM_CONSOLE_EVENT_PENDING`
  (`0` = unbounded); profile-aware width, capability invariant.
- **Standalone**: `python -m nomorals.console [demo|doctor|health|json|tool-spec]`
  — careful: `python -m nomorals.console` is the department proof,
  not the fullscreen TUI (that stays the `console` command).
- **Wave 11B**: `/`-prefixed completion works (dispatch always
  accepted it), discovery returns copies under lock, event-buffer
  retained history is bounded (owner pending never dropped),
  history numbering is true position, dashboard export is atomic.
- **Wave 12E**: leading `/` accepted for every command (parity
  with completion); handled commands learn true-label (name only);
  `handle_many` parallel lanes, same-command FIFO. Docs:
  `docs/CONSOLE_DEPARTMENT.md`.

## Wave-14 completion

- Command lanes hardened: failed commands count as failed (not
  completed), pending submissions are bounded with backpressure
  (`NM_CONSOLE_MAX_PENDING`, 0 = unlimited; oldest queued sheds,
  counted), `cancel_pending()`, event-driven `wait_idle` (no
  polling), ANSI/wide-char-safe truncation via the palette.
- `transcript.py` — session transcript export (markdown/json/
  plain), accessible plain-text snapshot summary for screen
  readers/pipes/`NO_COLOR`, parallel multi-session rendering,
  standalone `python -m nomorals.console.transcript demo|doctor`.
- Session recording is bounded (`NM_CONSOLE_RECORDING_MAX`,
  0 = unlimited, drops counted) and saves atomically.
- Serial-queue posture: typed commands dispatch to reserved
  owner-interactive PriorityLaneExecutor lanes; panels/views/
  commands/search batch in parallel with per-session FIFO, aging
  and backpressure (`NM_CONSOLE_WORKERS`, 0 = unlimited).
  Capability never shrinks with terminal size — narrower lanes,
  same console.

- **Console rebuild (owner specs)**: GodConsole now emits the real
  cyber-stealth truecolor palette (cyan #00F0FF borders, amber
  #FFB000 warnings/owner events, icy #A3B8CC text, ﹝◉﹞ mark),
  one snapshot + one status block per frame, every line
  width-truncated by visible width, logs muted by default
  (`[l]` toggles, owner events break the mute), two hint rows so
  no key label truncates. Fake controls removed: unknown console
  commands and unwired handlers say so honestly instead of
  "(sent to Devon)"/echo. GodScreen Esc clears an active feed
  filter before quitting. Per-control audit:
  `tests/test_console_rebuild_audit.py`.

## Parity surface (wave 278)

`nomorals.console.query.console_query` — 35 actions. Catalog reads
(status/home/actions/help/specialists/capabilities) create nothing
and answer counts only; content, filters and writes are
tenant+owner scoped and POST-only at `GET|POST /v1/devon/console`.
`python -m nomorals.console <action>` (legacy demo/doctor/health/
json/tool-spec JSON preserved), the `console_department` brain
tool and `nomorals.console.tools` (legacy verb shapes preserved)
delegate here. There is no `nm` console verb and no chat
`/console` verb in the tree; plain words ride the `command`
action (`console status`, `/console themes`). Terminal-only verbs
(fullscreen `console`, `dashboard --watch`, `clear`, arbitrary-path
`export`) are refused in words on this surface; `export` is the
confined action. State: failure ledger `<home>/failures/console.json`,
recordings/exports under `<home>/data/console/`; missing reads
empty and creates nothing, corrupt/symlinked stores are refused
and never emptied or overwritten.
