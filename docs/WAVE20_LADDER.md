# Wave 20 (builder C) — evolution velocity + harder missions

A system that stays where it was built is not autonomous, and static
must never be silent. This wave gives the ladder a durable memory of
its own runs and a velocity verdict over them, plus three harder
missions combining the wave-18/19 failure classes. Ownership:
`nomorals/capability_ladder/**`, `tests/test_wave20_ladder.py`, this
doc (+ the wave-20 section in `docs/CAPABILITY_LADDER.md`).

## Evolution-velocity ledger (`capability_ladder/evolution.py`)

Append-only JSONL at `<NM_HOME>/state/capability_ladder/
capability_ladder_history.jsonl` (state dir passed in explicitly
wins; an explicit `.jsonl` path is used as-is). Recording is opt-in
— measuring never silently writes state:

```bash
python -m nomorals.capability_ladder run --seed 17 --record-history \
    --stale-assumptions 1 --adoption-lag-days 6 --adoption-lag-days 12
python -m nomorals.capability_ladder velocity [--window-days 14]
# exit 0 only when evolving, else 2
python -m nomorals.capability_ladder history [--limit 20]
```

```python
from nomorals.capability_ladder import run_ladder, velocity_report
report = run_ladder(seed=17, history_state_dir=state_dir,
                    stale_assumptions=radar_stale_count,
                    adoption_lags_days=radar_lags)
velocity = velocity_report(state_dir)   # or report["evolution"]["velocity"]
```

Each entry keeps per-mission held-out scores/passed, claim level,
seed, stale-assumption count and adoption lags (`None` = not
supplied, never invented), and is hash-chained to the previous entry
(`prev_sha256`/`entry_sha256`) so history cannot be quietly
rewritten to manufacture velocity. Corrupt lines are counted and
named by line number; appending onto a corrupt tail is refused
until the root cause is repaired; a tampered entry breaks the chain
and marks the verdict untrustworthy.

Velocity inputs, all reported, none hidden:

- **Capability delta per elapsed day**, computed on the missions
  *common* to the compared runs — adding harder missions cannot fake
  a drop and dropping missions cannot fake a rise (dropped missions
  are named). Same-instant runs report `null` per-day, not infinity.
- **Missions added**: a harder instrument with the new missions
  passed is evolution even at a flat mean; added-and-failing is not.
- **Stale-assumption count** (latest + delta): a rising count is
  named decay with a next action.
- **Tech-adoption lag** (mean days): lag beyond the window is named
  as standing still. Fresher caller inputs override recorded ones.

Verdicts: `evolving` (improvement inside the window),
`regressing` (common-mission score fell inside the window),
`static_regression` (no improvement for the whole window — named,
with reasons and next actions), `no_improvement_yet` (history
shorter than the window; the date static trips is projected in
`static_regression_at` in advance), `insufficient_history` (fewer
than two runs; unproven, not a pass). Default window 14 days.
Velocity never raises the claim ceiling: `local_slice_only` until
the live-proof gates pass.

### Velocity proof (real runs, isolated NM_HOME)

Recorded the wave-19 7-mission ladder at T (0.4244 → 1.0,
stale=4, lag=[30]) then the wave-20 10-mission ladder at T+2d
(0.3603 → 1.0, stale=1, lags=[6,12,3]): verdict `evolving`,
common-mission delta 0.0 over 2.0 days, **missions_added_total=3**
(the three wave-20 missions, all passed), stale delta −3, mean
adoption lag 7.0 days, hash chain ok, claim `local_slice_only`.
Re-queried at T+40d with no new run: `static_regression`,
static_days 38.0 — silence trips the named regression, exactly as
intended. CLI `--record-history`/`velocity`/`history` smoke-tested
end-to-end (velocity exits 2 on `insufficient_history`).

## Harder missions (10 total, was 7)

| Mission | Combination the producer is not told | Shallow v1 | Learned v2 |
|---|---|---|---|
| `multi_route_parity_exactly_once` | 6–8 messages × telegram+whatsapp; seeded first-attempt route failures (ambiguous ack after delivery, drop before delivery) on both surfaces; per-route live-edit limits (bot_api 1–2, mtproto 6, userbot 3, whatsapp 0–1) vs 3–5 chunk streams | primary route, stream everywhere (truncated where capped), blind failover with no idempotency key (ambiguous ack → duplicate) | route whose edit limit fits, else coalesce to one final send (parity = same final answer, not same mechanism); per-route edit adaptation on failover; stable idempotency key per (surface, message) so ambiguous acks dedupe |
| `polyglot_workkind_owner_latency` | CPU + blocking-IO (one seeded job wedges) + owner-interactive jobs arriving together, tight owner deadlines | one GIL thread lane FIFO: CPU starves owner, wedge blocks everything behind it forever | work-kind lanes (owner lane never queues behind bulk, CPU to process/polyglot pool, blocking IO isolated with wedge timeout + retry on spare worker); CPU results really computed in a subprocess — native C when `cc` is present, Python process otherwise, probe+choice+fallback recorded |
| `tech_radar_stale_adoption_rollback` | stale/contradicted assumptions + signal feed: stable signals superseding them, a shiny experimental trap breaking the live contract, a beta signal, one stale assumption with no signal | adopt newest signal per param straight to prod (trap ships), no canary/snapshot, assumptions untouched | audit → snapshot → staging canary vs live contract (stable adopted, trap fails canary in staging and is rejected, beta watchlisted) → retire superseded assumptions, stale-with-no-signal stays open and counted, adoption lags recorded, rollback proven by SHA-256 |

Seeded held-out as before: variant from seed, acceptance derived
separately in `verifiers.py`, rerun on seed+100003, generalisation
gap reported. Setup materialises public files plus a world file
(failure schedule / wedged job) consulted only by the
transport/scheduler environment; strategies read public files and
the receipts the environment returns. Failure categories are true
labels (e.g. route recovery means recovered delivery — exactly one
exact visible copy — not merely attempted failover).

### Baseline (seed 17, local slices, claim `local_slice_only`)

Before mean **0.3603** → after held-out **1.0000**, learning delta
**+0.6397**, **10/10** passed held-out, generalisation gap 0.0,
0 interventions, ~7.1s wall, 47 subprocess calls, $0. Wave-20
missions before → held-out: route-parity 0.3208 → 1.0 (+0.6792),
work-kind/polyglot 0.1739 → 1.0 (+0.8261), tech-adoption
0.1375 → 1.0 (+0.8625). Seed 4242: 0.4239 → 1.0 (+0.5761), 10/10.
Seed 999: 0.3805 → 1.0 (+0.6195), 10/10. (Wave-19 baseline for
comparison: 7 missions, 0.4244 → 1.0.) Reproduce:
`python -m nomorals.capability_ladder run --seed 17`.

This is a harder instrument and an honest floor — not a live
capability claim. Live proof is still owed (below).

## Integrator notes

- **Required test updates outside builder-C ownership**: the ladder
  now has 10 missions. `tests/test_wave17_capability_ladder.py:58,128`
  (`missions_passed_heldout == 7`) and
  `tests/test_wave19_ladder.py:62,64,65` (`len(MISSIONS) == 7`,
  passed/total `== 7`) must become `10` (or `len(MISSIONS)`).
- Schedule `run --record-history` (e.g. daily) in deployment and
  alert on `velocity` exit 2; feed `--stale-assumptions` /
  `--adoption-lag-days` from tech radar so decay inputs are real,
  not absent. The adoption mission's `adoption_lags_days` and
  `stale_remaining` are the same shape the ledger consumes.
- Nothing here cages Devon: the ledger measures movement and names
  stasis; it adds no moral filtering, no artificial limits, and no
  restriction on self-provisioning.

## Gates / still owed (never claim past these)

1. Real live probes (provider + deployment + surface) via the
   wave-19 live-proof harness; until then claim stays
   `local_slice_only` regardless of scores or velocity.
2. Ladder missions run by Devon herself on a live provider (local
   producers are deterministic slices proving the instrument).
3. Evolution ledger running on a real schedule in deployment over
   real elapsed weeks, with tech-radar stale/lag inputs wired —
   velocity over synthetic timestamps proves the instrument, not
   yet Devon's trajectory.
4. Multi-route parity on real Telegram/WhatsApp routes (Bot
   API/MTProto/userbot, WhatsApp routes) with real edit limits and
   real ambiguous acks; simulated transport proves the logic.
5. Work-kind lanes observed under real group load on the deployment
   host (owner latency, wedge isolation), not only tick simulation.

## Tests

`tests/test_wave20_ladder.py` — 19 tests: wave-20 mission deltas +
artifacts + fresh-seed generalisation, ledger location/append-only/
hash-chain/corruption/tamper refusal, velocity verdicts
(evolving/static/regressing/insufficient/no-improvement-yet),
missions-added evolution, dropped-mission anti-fake, stale/lag
inputs, runner recording, CLI exit codes. Run isolated:
`env -i … NM_HOME=<tmp> venv/bin/python -m pytest
tests/test_wave20_ladder.py` — 19 passed.
