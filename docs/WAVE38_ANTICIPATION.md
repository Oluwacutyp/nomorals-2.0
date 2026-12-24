# Wave 38 — Evolution loop production binding

Base `7356fa76`. Wave 37 wired the loop and named the seams:
*live state mapping + ladder ledger reader + scheduler
registration, journal persistence across restarts.*
`nomorals/agents/partner/evolution_binding.py` is that binding at
the composition layer, and the partner runtime registers it on
the idle ticker at boot (guarded; boot failure recorded by name,
never breaks chat; published as `context.extras["evolution_loop"]`).

- **Persistent state**: `<state>/evolution_loop/state.json`
  (atomic tmp+replace, never torn) + `journal.jsonl`
  (append-only, fsync, idempotent persist). Restart rebinds the
  same loop: journal seq continues, foresight samples and
  weaknesses survive, applied changes stay rollback-able by
  journalled priors (absent-key sentinel serialized explicitly).
  Corrupt journal lines counted/named; corrupt state refuses by
  name instead of resetting to amnesia.
- **Real velocity**: reporter bound to
  `tech_radar.velocity_from_ladder_entries`; entries read from
  the real capability-ladder ledger (`load_history`), corrupt
  ledger lines surface in the report, absent ledger is an empty
  history — never invented samples.
- **Scheduler**: labelled idle spec (`evolution_loop_cycle`,
  learning category, cooperative/preemptible) beside the
  anticipation/tech-radar jobs; each run is one full cycle
  (curriculum → proposal → gate → velocity re-feed) persisted,
  with the velocity verdict's scheduling action returned by name.

The gate still decides every self-proposed change; persistence
widens nothing. Live foresight samples from real deployments
remain owed, named in `health()["live_foresight_owed"]`.

## Tests

`tests/test_wave38_anticipation.py` — 5 tests: cycle persists +
rebinds (incl. pre-restart rollback exactness), absent ledger
honesty, corrupt state/journal naming, idle spec runs a cycle.
Wave-36/37 anticipation suites re-run alongside.
