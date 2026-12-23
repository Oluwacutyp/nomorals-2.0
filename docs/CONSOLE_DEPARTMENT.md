# Console department

The terminal surface as a complete corporation: `palette`,
`themes`, `dashboard`, `commands`, `discovery`, `godconsole`,
`cockpit`, `alerts`, `widgets`, `debug`, `recording`, `termux`,
and the `department` organ (parallel panels/views/commands/search,
bounded owner-never-dropped event buffer, metrics, QA, doctor,
tool spec `console_department`).

Commands dispatch on reserved owner-interactive lanes (slow
commands finish in background — the UI never freezes); a leading
`/` is accepted for every command, matching completion. Every
handled command learns under its true label (command name only,
crash = errored, unrecognized lines belong to the brain and record
nothing); `ConsoleCommands.handle_many` runs independent commands
in parallel with same-command FIFO.

Standalone (department proof, not the fullscreen TUI):

    python -m nomorals.console demo|doctor|health|json|tool-spec
