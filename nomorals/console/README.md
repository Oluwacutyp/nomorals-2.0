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
