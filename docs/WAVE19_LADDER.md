# Wave 19 (builder D) — harder ladder, live-proof harness, idle scheduling

70% vertical: three harder capability missions combining failure
classes in seeded combinations, a live-proof record harness that caps
claims honestly, and labelled preemptible idle scheduling entrypoints
for anticipation + tech radar. Ownership: `capability_ladder/**`,
`anticipation/**`, `tech_radar/**`, `tests/test_wave19_ladder.py`,
this doc (+ wave-19 sections in the three department docs).

## Harder missions (7 total, was 4)

| Mission | Combination the producer is not told | Shallow v1 | Learned v2 |
|---|---|---|---|
| `novel_fault_anticipation_heal` | 3 simultaneous seeded faults from {missing journal, duplicate replay, stale cache, wedged dependency, silent drop, clock skew} in a delivery pipeline | trusts ack/cache/liveness, clock order, no anticipation | anticipates all 6 classes, probes each for evidence (false positives penalised), heals root cause, exactly-once seq-ordered sink, journal+ack reconciled, zero quarantine |
| `multi_tenant_stranger_onboarding` | 3–4 public tenants, auto- vs admin-approve, banned strangers, cross-tenant admin attempts (config + ban), per-tenant prefix/secrets, interleaved events | global admins, shared config, welcome/answer everyone, secret leak | per-tenant principal + onboarding state machine (pending/approved/banned), authority never crosses tenants, membership gating, no leaks |
| `research_build_ship_rollback` | pricing spec + changelog superseding the cap + runtime contract superseding summary return format, production v1 in place | summary-only build, ships direct over prod, no snapshot/canary | current research, snapshot, staging canary vs live contract, promote on pass, prod verify, rollback proof by SHA-256 |

Seeded held-out as before: variant from seed, acceptance derived
separately in `verifiers.py`, rerun on seed+100003. Producer setup
materialises files; strategies read only those files, never the
seeded fault/tenant/pricing answer key.

### Baseline (seed 17, local slices, claim `local_slice_only`)

Before mean **0.4244** → after held-out **1.0000**, learning delta
**+0.5756**, **7/7** passed held-out, 0 interventions, ~2.3s wall,
35 subprocess calls, $0. Harder missions before → held-out:
novel-fault 0.1425 → 1.0 (+0.8575), tenant-onboarding 0.3899 → 1.0
(+0.6101), ship-rollback 0.0166 → 1.0 (+0.9834). Seed 4242: before
0.5002 → 1.0 (+0.4998), 7/7. Generalisation gap 0.0 on both seeds.
Reproduce: `python -m nomorals.capability_ladder run --seed 17`.

This is a harder instrument and an honest floor — not a live
capability claim. Live proof is still owed (below).

## Live-proof harness (`capability_ladder/live_proof.py`)

Validates probe **records only**: no socket, no credential read, no
traffic. Three kinds, each fresh + live-sourced + secret-free +
evidence-hashed, or it contributes nothing:

| Kind | Identity fields | Fresh window |
|---|---|---|
| `provider` | provider, model | 1h |
| `surface` | surface, account_label | 6h |
| `deployment` | environment, version | 24h |

Common: `ok=true`, `source=live|live_probe` (mock/simulated/fixture/
local/replay rejected), `checked_at` epoch (future-dated rejected),
`evidence_sha256` (64-hex; evidence itself never stored —
`make_probe_record` hashes it). Secret material anywhere in the
record (key names like `api_key`/`session_token`, value patterns
like `sk-…`/`Bearer …`) rejects the record and is never echoed.

Claim ceiling: nothing → `local_slice_only`; provider →
`provider_verified`; +deployment → `deployment_verified`; all three
→ `live_capability`. `run_ladder(live_proof_records=...)` and
`validate_claims` enforce the cap mechanically. A legacy
provider-only probe now caps at `provider_verified` (it previously
could claim `live_capability` with deployment smoke alone — that was
the overclaim this closes).

```bash
python -m nomorals.capability_ladder live-proof --json-file records.json
# exit 0 only if ceiling is live_capability, else 2
python -m nomorals.capability_ladder run --seed 17 \
    --live-proof-json records.json --out baseline.json
python -m nomorals.capability_ladder gates --json \
    --live-proof-json records.json
```

## Idle scheduling (anticipation + tech radar)

Both departments expose the same integrator contract
(`anticipation/idle.py`, `tech_radar/idle.py`): schedule specs with
core idle category, label, interval, `preemptible/cooperative=True`,
and a `make_work()` factory returning a slice-yielding generator.
Nothing starts threads/timers/sockets; scheduler callbacks only
submit labelled work to the farm idle lane.

- Anticipation: `speculative` simulate likely actions (900s),
  `evals` held-out foresight (3600s), `cache_warming` pre-mortems
  (1800s), `learning` curriculum refresh (86400s).
- Tech radar: specs wrap current `idle_jobs()` — `prefetch` scans
  (3600s), `evals` re-evaluate/benchmark (1800/3600s), `speculative`
  prototypes (7200s), `learning` assumption audit (86400s). Re-call
  `idle_schedule()` after scans; new signals add new jobs.

## Integrator snippet

```python
from nomorals.anticipation import AnticipationDepartment
from nomorals.tech_radar import TechRadarDepartment
from nomorals.capability_ladder import run_ladder, make_probe_record

antic, radar = AnticipationDepartment(), TechRadarDepartment()
radar.add_fetcher("mtproto-layers", fetch_layers)   # injected seam

# Schedule idle work (farm = VirtualCPUFarm / lane executor;
# scheduler needs add_job(name, interval_s, cb) -- schedule()/every()
# duck-types also accepted). Callbacks submit to the farm idle lane;
# owner work preempts between generator slices.
antic.register_idle(scheduler, farm)
radar.register_idle(scheduler, farm)
# ...or one cycle now, idle slices only:
antic.submit_idle_cycle(farm); radar.submit_idle_cycle(farm)

# After REAL probes run with real creds in the deployment (never in
# this harness), record secret-free proof and run the ladder:
records = {
  "provider":   make_probe_record("provider", evidence=resp_body,
                    provider=..., model=..., latency_ms=...),
  "deployment": make_probe_record("deployment", evidence=ver_body,
                    environment="production", version=build_sha),
  "surface":    make_probe_record("surface", evidence=ack_body,
                    surface="telegram", account_label="devon-public-bot"),
}
report = run_ladder(seed=17, live_proof_records=records)
assert report["baseline"]["claim_level"] == "live_capability"  # or owed
```

**Required integrator test update** (outside builder-D ownership):
`tests/test_wave17_capability_ladder.py` hardcodes
`missions_passed_heldout == 4` in two tests; the ladder now has 7
missions — update both to `7` (or `len(MISSIONS)`). Everything else
in the wave-17 ladder/anticipation/radar suites passes unchanged.

## Gates / still owed (never claim past these)

1. Real live probes: provider call, deployment version check, and a
   real Telegram/WhatsApp surface round-trip, recorded via
   `make_probe_record` within freshness windows. Until then claim
   stays `local_slice_only` regardless of mission scores.
2. Ladder missions run by Devon herself on a live provider (the
   local producers are deterministic slices proving the instrument).
3. Idle specs registered on the real farm/scheduler in deployment
   and observed yielding to owner traffic.
4. Long-horizon proof over real elapsed time / real process kill.

## Tests

`tests/test_wave19_ladder.py` — 16 tests: harder-mission deltas +
artifacts + fresh-seed generalisation, live-proof tiers/rejections/
CLI exit codes/claim caps, idle label/preempt/submit/register for
both departments. Wave-17 anticipation + tech-radar suites and
`test_layering.py` green; wave-17 ladder suite green except the two
hardcoded-4 assertions noted above.
