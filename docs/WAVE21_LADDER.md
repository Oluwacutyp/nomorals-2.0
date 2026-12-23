# Wave 21 ladder — harder combinations + live-schedule readiness

Builder D. Base main `7e965cf3` (wave 20, 10 missions). Claim stays
**`local_slice_only`**: everything here is independently verified
local slices; no live provider/surface/deployment proof is claimed,
no traffic was generated, no real schedule was installed.

## Three harder missions (13 total)

Each combines failure classes from earlier waves in a seeded
combination, shallow v1 fails, learned v2 must generalise to a fresh
held-out variant (seed + 100003), verifiers are separate reference
logic in `verifiers.py`.

| Mission | Combination | v1 (shallow) | v2 (learned) |
|---|---|---|---|
| `stranger_roster_moderation_parity` | multi-tenant stranger onboarding + graduated moderation (warn → mute → tenant-admin unmute) + silent-roster truth (roster snapshot, not speakers — the MTProto roster lesson) + duplicate event delivery (exactly-once by `event_id`) + cross-tenant authority attempts | welcome-all, global admins, roster = whoever spoke (silent members vanish), no moderation, duplicates reprocessed, secret leak | per-tenant principals + onboarding state machine, roster incl. silent, graduated moderation, dedupe |
| `deployment_crash_rollback_velocity` | real deploy worker crashes mid-promotion (`os._exit(3)`, seeded step) + candidate with two seeded contract defects + rollback snapshot + evolution-velocity ledger with stale/lag inputs | ship ignoring the crash, no snapshot/canary, velocity claimed `evolving` by fiat, ledger passed-flag lies | snapshot → crash detected via incomplete journal → rollback proven by SHA-256 → canary fails → root-cause fix (clamp batch, restore return format) → re-canary → promote → velocity reported exactly as the hash-chained ledger computes it |
| `suite_failure_causal_heal_generalization` | failing suite clustering into 3 seeded root causes across modules (paginate boundary, cache tenant key, journal missing parent, backoff cap — 3 of 4 per seed) | quarantine red tests with skips, claim green, causes stay alive | cluster by root cause, fix each cause in source from the contract, tests untouched (hash-checked), held-out cases on fresh inputs must pass |

Seed 17, full 13-mission ladder: before mean **0.3084** → after
held-out mean **1.0000**, learning delta **+0.6916**, 13/13 passed
held-out, generalisation gap 0.0, 0 interventions, ~14s wall,
68 subprocess calls, $0 (local). Wave-21 missions before → held-out:
roster/moderation 0.275 → 1.0, deploy-crash/velocity 0.1313 → 1.0,
suite causal heal 0.0 → 1.0. Fresh seed 4242 (wave-21 subset):
before mean 0.1384 → held-out 1.0, 3/3.

## Live-schedule readiness (code-side only)

`nomorals/capability_ladder/schedule.py`:

- `build_daily_job_spec(...)` — daily job as data: cron
  `17 3 * * *`, systemd `OnCalendar=*-*-* 03:17:00`, exact argv
  (`-m nomorals.capability_ladder daily-run --seed … --state-dir …
  --window-days …`), exit-code contract (0 evolving, **2 velocity
  alert**, 1 run failure), `installed: False`.
- `install_schedule(spec, target_dir=None, apply=False)` —
  **dry-run by default**: returns the plan (crontab line, systemd
  units, operator steps), writes nothing. `apply=True` requires an
  explicit target dir and writes only unit/snippet files there; it
  never invokes `crontab`/`systemctl`. Enabling a real timer is an
  operator/integrator step on the deployment host — **no real
  schedule was installed by this wave**.
- `daily_run(...)` / CLI `daily-run` — what the job executes: runs
  the ladder recording history (`--record-history` semantics),
  feeds tech-radar stale-assumption / adoption-lag inputs when
  present, writes `velocity_alert.json` in the state dir on alert
  (and clears it when resolved), exit 2 on any alert condition
  (non-evolving verdict, missions not all passed, unreadable
  tech-radar inputs). First-ever run alerts
  `insufficient_history` — silence/thin history is not evolution.
- `load_tech_radar_inputs(...)` — explicit `--tech-radar-json`, else
  `<state_dir>/tech_radar_inputs.json`, else
  `<NM_HOME>/state/tech_radar/inputs.json`. Accepts direct
  `{stale_assumptions, adoption_lags_days}` or raw
  `{assumptions:[{status}], signals:[{maturity,
  available_days_ago, adopted}]}` (stale/contradicted counted;
  stable/GA unadopted signal ages are the lags). Absent inputs are
  recorded as absent (`present: False`, values `None`) — never
  invented. No tech-radar producer writes this file yet; that
  wiring is owed to the integrator/tech-radar owner.

CLI: `schedule-spec`, `schedule-install [--apply --target-dir DIR]`,
`daily-run [--seed] [--state-dir] [--tech-radar-json] [--missions]`.

## Integrator notes

- Mission-count pins outside this builder's ownership need
  10 → 13: `tests/test_wave17_capability_ladder.py` (lines 58, 128:
  `missions_passed_heldout == 10`), `tests/test_wave19_ladder.py`
  (lines 62, 64, 65), `tests/test_wave20_ladder.py` (lines 63, 65,
  66). Not edited here per ownership.
- Owed live gates unchanged: live provider probe, deployment smoke
  in target deployment, real Telegram/WhatsApp rooms, long-horizon
  real elapsed time, plus now: actually installing the daily timer
  on the deployment host and a tech-radar producer for
  `tech_radar_inputs.json`.
