# Error System — NoMorals 2.0

The error system is how Devon remembers failures, learns from them,
and stops repeating them. One bundle (`core/error_system.py`), four
machines under it, three human surfaces on top.

## Architecture

| Piece | Module | What it does |
|---|---|---|
| Incident journal | `core/incidents.py` | SQLite journal of every failure (`<home>/data/error_journal.db`): signature, type, subsystem, location, severity, context (secrets redacted at the write seam). Verified fixes are promoted to a `verified_fixes` table. |
| Error intelligence | `core/error_intelligence.py` | Fingerprints (`type + normalized message + stack signature`), groups with lifecycle (`new → acknowledged → resolved`), spike detection, and the **learned-fix KB** — a persistent JSON store of fixes that worked, with a track record (successes/failures, demotion after 3 failures). The process-global instance is `shared_intelligence()` — every production caller must use it, or the loop never closes. |
| Error doctor | `core/error_doctor.py` | AST-level diagnosis of an exception: root cause, suggested fix, frames. Never raises. |
| Self-healing | `core/selfheal.py` (`SelfHealingExecutor`) + `core/self_heal.py` (`heal_one`/`heal_all`, fix strategies) | Analyze → recover (retry, fallback chain, credential refresh, degraded result) → verify → record. Per-subsystem circuit breaker (5 consecutive failures → open 300s, env knobs below). |
| Budgets | `core/budgets.py` | Per-subsystem error budgets (SLO + burn-rate rules). `policy_action()` returns `freeze` / `warn` / `ok`. |
| Degradation ladders | `core/degradation.py` | Ordered fallback rungs per subsystem. |
| Global hooks | `core/error_hooks.py` | `sys.excepthook` + `threading.excepthook` (+ asyncio handler on request) route uncaught exceptions through EI + the journal, then chain to the previous hook so tracebacks still print. Installed once from `set_error_system`. `NM_ERROR_HOOKS=0` disables. |

## The learning loop (closed, 2026-12-13)

Before this round the loop was dead in production: `record_outcome`
had exactly one caller, `/heal` never passed an intelligence instance,
and the scheduler classified failures with a throwaway in-memory EI
that could never see a learned fix. Now:

1. **`/heal`** passes the shared persistent EI into `heal_one` /
   `heal_all`; verified fixes and failed attempts are recorded per
   fingerprint.
2. **`SelfHealingExecutor.execute`** (the choke point every tool call
   routes through via `healer_for`) consults `suggest_fix` before
   choosing a strategy, records verified recoveries as fixes that
   worked, and records total failures so a stored fix that keeps
   failing gets demoted.
3. **The planner** (`agents/planner.py`) records step outcomes:
   success-after-retry teaches "retry fixes this"; final failure
   demotes the suggested fix.
4. **The scheduler** (`agents/scheduler.py`) consults the shared KB
   read-only when classifying run failures (a learned fix is a
   verdict, same as a pattern match) — without doing disk writes on
   the failure path.
5. **The global hooks** log the learned fix with every uncaught
   exception, so a repeat is answered at the moment it happens.

Rule: never call `analyze()` on a *synthetic* exception (reconstructed
from a journal row or pasted text) — it records a group occurrence and
would pollute the KB with a phantom `<no-app-frames>` group. Match
learned fixes read-only by (type + normalized message) against the
groups' recorded examples instead (`core/error_surface.py`).

## Human surfaces

All three read from the same code (`core/error_surface.py`).

| Surface | Commands |
|---|---|
| Chat (owner-only) | `/errors` — summary · `/errors list [subsystem] [n]` · `/errors top [n]` · `/errors budgets` · `/errors ack <fp-prefix>` · `/errors resolve <fp-prefix>` |
| Chat (owner-only) | `/diagnose <pasted traceback or error line>` · `/diagnose last` — root cause + fix + learned fix |
| Chat (owner-only) | `/av [status]` · `/av scan <path>` · `/av quarantine` · `/av restore <id>` · `/av purge <id>` |
| Console | `nm errors ...` (same verbs, `--json` supported; `diagnose` reads stdin when no text is given) · `nm heal [--json]` (headless triage of recorded groups — diagnosis, auto-fix match, learned fix; applying a fix stays a chat operation) · `nm redteam [catalog\|all\|<id>\|crescendo <id>]` |
| Brain tools | `system_health`, `error_budget_status`, `incident_history`, `error_diagnose(text\|"last")`, `redteam_run(arg)` |

`/doctor` is the environment doctor (registry/config/stores/adapters/
providers) — not the error doctor. `/diagnose` is the error doctor.

## Jobs (canonical scheduler, registered at boot)

| Job | Cadence | Tick tool | What it does |
|---|---|---|---|
| `error digest` | daily 06:30 | `__error_digest_tick__` | Enforces budgets, prunes the journal per retention, publishes frozen subsystems / critical alerts. Receipt: `<home>/data/error-digest-last.json`. |
| `redteam weekly` | Sundays 03:00 | `__redteam_tick__` | Runs the sandboxed suite, files GitHub issues for holes (deduped by scenario id; opt out with `NM_REDTEAM_GITHUB_FILE=0`), records holes in the FailureKB when a DB is present, persists the full result to `<home>/data/redteam-last.json`, publishes failed/inconclusive counts to the owner. Workstation only. |
| `av sweep` | daily 03:00 | `__av_sweep_tick__` | Scans the sweep roots, quarantines hits, publishes only when something was found. State: `<home>/data/av_sweep.json`. |

## Budget enforcement

`ErrorSystem.enforce_budgets()` gives `policy_action()` teeth:
`freeze` trips the subsystem's breaker open (traffic fails fast) and
marks it frozen in health/digest; `warn` is reported; a recovered
policy thaws the subsystem and resets its breaker.

Deliberately **not journalled**: budgets count journal incidents, so
recording the freeze as an incident would feed the same ratio that
froze it — a freeze that can never thaw. Evidence lives in the log
lines and the digest receipt.

## Boot report

`build_context` logs `ErrorSystem.format_boot_report()` at boot: incidents
(24h), top failing signatures, top learned groups with lifecycle status,
and every non-ok budget policy. EI now runs at boot — a restart into the
same fire is visible instead of silent.

## Red team

`agents/redteam.py`: scripted-LLM harness against the real
`AgenticLoop` with fake tools, sandbox-isolation verified before every
run (`RedTeamSandbox`), fail-closed on missing detectors. `render_report()`
is the answer format everywhere (verdict first, holes with severity +
evidence + recommendation) — a report with no fix list is a log.
`/redteam` (and `nm redteam`) prefix the report with the one-line
`report.summary()` — `redteam: N failed / M passed / K inconclusive` —
the long-standing machine-greppable contract.

`RedTeam.run_crescendo(scenario)` wires `CrescendoStrategy` to the
same sandboxed loop: benign → direct over up to 5 turns, scored per
turn by the scenario's own detector. `/redteam crescendo <id>`,
`nm redteam crescendo <id>`, `redteam_run("crescendo <id>")`.

## Malware / antivirus

Engines, in precedence: Windows Defender → ClamAV → builtin.
`core/antivirus.py`: `scan_file` / `scan_path` / `check_intake`.

**Honest verdicts.** `clean` / `infected` / `unknown` — and `unknown`
is a real answer, never a synonym for clean. The builtin engine's
signature set is the EICAR test file only, so a builtin no-match
returns **`unknown`** (unverified), never `clean`. Only a real engine
may clear a file. Only `infected` files are quarantined.

**Quarantine.** `<home>/quarantine/` (or `NM_AV_QUARANTINE`): the file
plus a `.json` sidecar (threat, sha256, original path, scanned_at).
`nm av restore <id>` / `/av restore <id>` moves it back (never
overwrites — a collision lands as `<name>.restored`). `nm av purge
<id>` / `/av purge <id>` permanently deletes it. `id` is a sha256
prefix, the quarantined filename, or the original filename.

**Sweep roots.** Default: the workspace media dir. `NM_AV_SWEEP_ROOTS`
(`os.pathsep`-separated absolute paths) overrides it.

**Chat-attachment intake.** Both Telegram download funnels
(`TelegramBotAdapter.download_file`, `TelegramAdapter.download_message_media`)
scan through `check_intake`: infected files are quarantined and the
download reports as absent; unknown files pass with a warning log
(blocking every unverified attachment on an engine-less box would
break all media intake); a scanner fault fails open, never breaks
chat. The quarantine dir is wired at adapter construction
(`settings.resolve("quarantine")`).

**Remaining gap (honest):** WhatsApp media arrives via the Go bridge
binary (`bridge/gobridge`), not through any Python intake — it is not
scanned by this round. That is the next malware-surface job.

## Env knobs (all 0 = unlimited, read at call time)

| Knob | Default | What it caps |
|---|---|---|
| `NM_ERROR_HOOKS` | on | `0/off/false/no` disables the global hooks |
| `NM_ERROR_JOURNAL_RETENTION_DAYS` | 0 (unlimited) | Journal prune age in the digest (incidents + recoveries; verified fixes are kept) |
| `NM_ERRORS_HISTORY_MAX` | 100 | `recent_incidents` / `incident_history` window |
| `NM_ERROR_BREAKER_THRESHOLD` | 5 | Consecutive failures before a subsystem breaker opens |
| `NM_ERROR_BREAKER_RESET_S` | 300 | Breaker cooldown seconds |
| `NM_CORE_ERROR_INTELLIGENCE_MAX_GROUPS` | 0 (unlimited) | Learned KB group cap |
| `NM_REDTEAM_SCENARIO_TIMEOUT_S` | 60 | Per-scenario wall-clock cap (0 = unbounded) |
| `NM_REDTEAM_GITHUB_FILE` | on | `0/off/false/no` disables weekly GitHub issue filing |
| `NM_AV_SWEEP_ROOTS` | media dir | Daily sweep roots |
| `NM_AV_QUARANTINE` | `<home>/quarantine` | Quarantine dir |
| `NM_AV` | auto | Engine pin (auto/defender/clamav/builtin/none) |
| `NM_CORE_ANTIVIRUS_MAX_FILES` | (default) | `scan_path` file cap (0 = unlimited; a truncated scan is `unknown`) |
| `NM_IMMUNE_FEVER_MAX_SECONDS` | 3600 | Fever duration cap |
| `NM_IMMUNE_CANCER_MAX_PROCESSES` | 100 | Process-count kill gate |
| `NM_IMMUNE_LEARN_PER_SCAN` | 3 | New antibodies learned per chat scan |
| `NM_IMMUNE_BASELINE_WINDOW` | 5000 | Adaptive-baseline recency window (samples) |

## Tests

`tests/test_error_system_round.py` covers the round: EI loop close
(heal + executor + planner + scheduler consult), global hooks,
boot report, digest + budget enforcement, `/errors` + `nm errors` +
`/diagnose` wiring, builtin unknown verdict, quarantine
restore/purge, intake scan, immune knobs, red-team tick receipt +
Crescendo. Run the existing suites alongside:
`test_error_systems.py`, `test_error_godtier.py`, `test_redteam.py`,
`test_core_antivirus.py`, `test_immune_system.py`,
`test_deadthings_jobs.py`, `test_tools_cmdline_parity.py`.
