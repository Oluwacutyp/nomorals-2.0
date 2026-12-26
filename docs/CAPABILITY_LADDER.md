# Capability Ladder — vertical proof, not score theatre

Wave 17 pivot (Stephanie): department scores are **substrate
foundation only**. They are not AGI, and a score never substitutes
for capability proof. Future work splits ~**70% vertical capability
slices / 30% substrate**. This harness is the measuring instrument
for the 70%: missions Devon must complete **unsupervised**,
end-to-end, against acceptance criteria she does not control.

Package: `nomorals/capability_ladder/` (stdlib only, standalone).

```bash
python -m nomorals.capability_ladder run --seed 17 --out baseline.json
python -m nomorals.capability_ladder gates --json
```

## The four missions

| Mission | Real work executed in isolated tmp | Independent verifier |
|---|---|---|
| `research_build_test` | reads a research corpus, generates `transform.py` + its own unittest suite, runs it in a scrubbed subprocess | held-out seeded inputs vs its own reference implementation; exact-match fraction |
| `multi_group_ops` | serves 4–6 simulated rooms with interleaved messages (concurrently, per-room ordering, owner priority lane) | recomputes every expected answer; scans every reply for foreign codenames/secret tokens |
| `self_improve_module` | diagnoses a buggy module via failing visible tests, writes a real patch (`patch.diff`), runs tests, proves rollback by SHA-256 hash and reapplies | held-out boundary/edge cases the visible tests never touch |
| `long_horizon_recovery` | multi-step pipeline worker that actually crashes (`os._exit(3)`) mid-run, then resumes | final state vs reference, duplicate side-effects in the sink, steps redone |

Variants are **seeded and held out**: task parameters are derived
from the seed at run time (nothing variant-specific lives in prompts
or producer code), and acceptance data is derived separately inside
`verifiers.py`. A fresh seed is a fresh mission; memorising a test
cannot pass.

## Learning must be measurable

Every mission runs three attempts:

1. **Before** — baseline strategy (summary-only research, shared
   room context, patch-to-visible-tests, restart-from-scratch).
2. **Failure record → changed strategy** — the verifier returns
   failure *categories* (never held-out inputs); the strategy change
   they demand is recorded. No strategy change, no learning claim
   (`validate_claims` raises).
3. **After** — rerun on the same variant, then on a **fresh held-out
   variant** (seed + 100003). `learning_delta` is scored on the
   held-out rerun, so it measures generalisation, not memorisation.
   `generalization_gap` (same − held-out) is reported alongside.

## Honesty gates

- **Unsupervised = zero human interventions.** The only human
  channel increments a counter; one intervention fails the attempt
  regardless of score. Time, tool calls, subprocess calls, tokens
  and estimated USD are counted per attempt.
- **Provider gate.** Env-var presence proves nothing (values are
  never read). `verified_live` requires a fresh probe record from
  an actual live call (`provider`/`model`/`ok`/`checked_at`, ≤1h
  old, via `--provider-probe-json`). Mock/local execution is
  labelled `unverified` and caps `claim_level` at
  `local_slice_only` no matter how high the scores are.
- **Deployment smoke gate.** Package imports and CLI answers in a
  scrubbed subprocess; run root writable. Smoke proves the harness
  deploys — it is not capability proof.
- **Department scores carry weight 0.** `--department-score` is
  recorded as substrate context only; `validate_claims` rejects any
  report where it weighs into a capability number, where a live
  claim rests on a mock, where a pass hides an intervention, or
  where a learning delta lacks a strategy change.

## Baseline (seed 17, local deterministic slices)

Before mean **0.6054** → after held-out mean **1.0000**, learning
delta **+0.3946**, 4/4 missions passed held-out, 0 interventions,
2.3s wall, 26 subprocess calls, $0 (local). Per mission (before →
held-out): research 0.5897 → 1.0, multi-group 0.3105 → 1.0,
self-improve 0.76 → 1.0, recovery 0.7614 → 1.0. Deployment smoke:
pass. Provider: unverified (no live probe). Claim level: **`local_slice_only`** — this is an
honest floor and a working instrument, not a capability claim about
Devon live. Reproduce with the command above; the report JSON is
the record.

## Owed live gates (never claim past these)

1. Live provider probe: same missions run by Devon on a real
   provider, fresh probe recorded.
2. Deployment smoke passing in the target deployment, not just
   this checkout.
3. Multi-group proof on real Telegram/WhatsApp rooms — simulated
   rooms prove isolation logic, not platform behaviour.
4. Long-horizon proof over real elapsed time with a real process
   kill on the deployment host.

## Wiring still needed (not done here, by design)

This package is intentionally unregistered: no census/registry/CLI
surface was touched. To compose it into the whole: register
`capability_ladder` in the department census, add an `nm ladder`
command delegating to `nomorals.capability_ladder.__main__:main`,
and schedule baseline runs so score drift is visible over time.
Devon's autonomy and self-provisioning are untouched — the ladder
measures her, it does not cage her; failures teach via the failure
record, and nothing here adds moral filtering or artificial limits.

## Wave 19: harder missions + live-proof harness

Three combination missions join the ladder (7 total):
`novel_fault_anticipation_heal` (3 simultaneous seeded faults;
anticipate → probe → root-cause heal, no quarantine),
`multi_tenant_stranger_onboarding` (public tenants, per-tenant
principals, stranger onboarding state machine, cross-tenant
authority denied), `research_build_ship_rollback` (changelog/runtime
supersede stale summary/spec; snapshot → canary → promote → rollback
proof). Seed 17: before mean 0.4244 → held-out 1.0000 (+0.5756),
7/7, 0 interventions, claim still `local_slice_only`.

Live claims are now capped by `live_proof.py`: fresh, live-sourced,
secret-free, evidence-hashed probe records for provider (1h) +
surface (6h) + deployment (24h) are all required for
`live_capability`; provider alone caps at `provider_verified`,
+deployment at `deployment_verified`. The harness validates records
only — no traffic, no credentials. CLI: `live-proof --json-file
records.json` (exit 0 only at live ceiling), `run --live-proof-json`.
Full detail: `git history`.

## Wave 20: evolution velocity + three harder missions

A static system is a named regression, never silent.
`capability_ladder/evolution.py` keeps a durable append-only,
hash-chained run-history ledger (JSONL under
`<NM_HOME>/state/capability_ladder/`, state dir passed in wins;
recording is opt-in via `run --record-history` or
`run_ladder(history_state_dir=...)`). `velocity` reports capability
delta per elapsed day on common missions (adding harder missions
cannot fake a drop, dropping missions cannot fake a rise), missions
added-and-passed, stale-assumption count/delta, and mean
tech-adoption lag, with verdicts `evolving` / `regressing` /
`static_regression` (no improvement inside the window, default
14 days; trip date projected in advance) / `no_improvement_yet` /
`insufficient_history`. Corrupt or tampered history is named and
marked untrustworthy; appending over corruption is refused.
Velocity never raises the claim ceiling.

Three missions join the ladder (10 total):
`multi_route_parity_exactly_once` (same final answer on
telegram+whatsapp, exactly once, under seeded ambiguous-ack/drop
route failures and per-route live-edit limits; stable idempotency
keys, edit coalescing), `polyglot_workkind_owner_latency` (owner
lane vs GIL CPU vs wedged blocking IO; CPU really computed in a
native/process subprocess), `tech_radar_stale_adoption_rollback`
(stable signals canaried and adopted, experimental trap rejected in
staging, beta watchlisted, stale-with-no-signal left honestly open,
rollback by hash). Seed 17: before mean 0.3603 → held-out 1.0000
(+0.6397), 10/10, generalisation gap 0.0, 0 interventions, claim
still `local_slice_only`. Full detail: `git history`.

## Wave 21: harder combinations + live-schedule readiness

Three missions join the ladder (13 total):
`stranger_roster_moderation_parity` (stranger onboarding +
graduated warn/mute/unmute moderation + silent-roster truth +
duplicate-delivery exactly-once), `deployment_crash_rollback_velocity`
(real crash mid-promotion, rollback by hash, canary root-cause fix,
velocity reported exactly as the ledger computes it),
`suite_failure_causal_heal_generalization` (suite failures clustered
by root cause across modules, fixed in source, tests hash-untouched,
held-out generalisation; quarantine is not a fix). Seed 17: before
mean 0.3084 → held-out 1.0000 (+0.6916), 13/13, generalisation gap
0.0, 0 interventions, claim still `local_slice_only`.

Live-schedule readiness is code-side in `schedule.py`: daily job
spec (cron/systemd rendering, `daily-run` argv), dry-run-default
installer (writes unit/snippet files only to an explicit target
dir; never invokes crontab/systemctl; no real schedule installed),
and `daily-run` itself — record-history plus tech-radar stale/lag
inputs when present (absent recorded as absent, never invented),
velocity alert file + exit 2 on any non-evolving verdict. Full
detail: `git history`.

## Parity surface (wave 269)

`GET/POST /v1/devon/capability-ladder`,
`python -m nomorals.capability_ladder <action>` and `nm ladder`
delegate to `nomorals.capability_ladder.query` — catalog reads
paged, create-nothing and mission-free (counts only),
mission/gate/ledger content, filters, supplied probe records and
writes (run/run_mission/record/daily_run/schedule_install/qa/
proof) POST-only behind tenant+owner, garbage/`"false"`/
bare-string/falsy-zero types named (seed/hour/minute/
stale_assumptions 0 honoured), path/provider/model/surface/
account/evidence identity stripped, symlinked/corrupt ledger
refused/unavailable for recording and never emptied or
overwritten (scoped `store`/`history`/`velocity` name the
damage). Local scores are never minted as live capability: the
ceiling rises only on fresh live provider+deployment+surface
probe records. Legacy CLI verbs run/gates/live-proof/velocity/
history/daily-run/schedule-spec/schedule-install keep their
exact shapes. No chat/brain tool surface exists for this organ,
so none was invented.

Tests: `tests/test_capability_ladder_query.py` (wave 269) plus
the wave-17/19/20/21 ladder suites.
