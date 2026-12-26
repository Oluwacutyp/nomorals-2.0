# Tech Radar + Be-First (wave 17, builder O)

Technology advances daily. Devon watches it move, prototypes what
matters, and — when nothing exists yet — invents it. Stephanie,
2026-12-23: *"even if it doesn't currently exist we can always be the
first"*; absence of precedent is not a limit, and existence proof beats
an assumed API limit (the SangMata lesson: the Bot API cannot list
members, but bot-token MTProto `channels.getParticipants` can).

Package: `nomorals/tech_radar/` — imports `nomorals.core` only (idle
categories). Everything external is an injected seam; the organ itself
opens no sockets and installs nothing.

## Pipeline

1. **Sources (injected fetchers).** `radar.add_fetcher(name, fetch)` —
   MTProto layer tracker, provider release feeds, package indexes,
   changelogs. A fetcher returns `Signal`s or dicts. A failing source
   is surfaced in the scan report and ledger; the scan continues.
2. **Dedupe + durable ledger.** Every signal/evaluation/prototype/
   gate/proposal/assumption-flag/mission is an append-only JSONL event
   (`Ledger`, fsync per append). Dedupe keys and known capabilities
   are replayed on startup, so restarts don't re-prototype old news.
3. **Evaluation vs departments.** Each signal is scored per department
   (hint, wants-overlap, keywords) with novelty (unseen capabilities;
   inventions score 1.0) and risk (maturity, source trust, breaking,
   cost, evidence). Verdict: `ignore` / `watch` / `prototype`.
4. **Prototype sandbox seam.** `run_prototype(signal_id, fn)` runs the
   callable through `Sandbox` (inject a subprocess/container runner
   for real isolation). Errors and budget overruns are recorded
   results, never silent adoptions.
5. **Eval gates, before and after.** `GateSpec(name, metric, baseline,
   threshold, higher_is_better)` — baselines are recorded *before* the
   prototype runs; after-gates judge sandbox metrics. A missing
   metric fails the gate. Failed eval ⇒ verdict `rejected_by_gate`,
   **no proposal is created**; the route is recorded so it can be
   fixed, not fossilised.
6. **Self-provisioning proposal.** Passing gates create a `Proposal`
   (action, department, risk, opportunity, rollback).
   `apply_proposal` goes through the injected applier seam (install /
   config flip / route switch — integrator-wired). The owner can
   always `owner_override=True` (recorded) or `veto_proposal`:
   sovereignty, never a cage.

## Stale-assumption audit

Designs built on old limits are registered with evidence, date, TTL,
the designs built on them, the workaround, the superseding route, and
the capability keywords that falsify them (`AssumptionRegistry`).
`audit_assumptions()` flags:

- **contradicted** — a new signal falsifies it (seeded example:
  "Telegram Bot API cannot list group/channel members" → superseding
  route bot-token MTProto `channels.getParticipants`; designs to
  re-examine are named in the flag);
- **stale** — evidence expired; re-verify before trusting the design.

Seeded assumptions also cover provider-ranking decay and the
anti-assumption "no product ⇒ cannot ship" (TTL 1 day, on purpose).

## Be-first pipeline

`start_mission(goal, benchmark=Benchmark(...), invented_route=...,
held_out=...)` → benchmark the best existing thing, name the gap,
invent the route (benchmark may be `None`: no precedent, status quo
is the bar, invent anyway) → `invent_signal(mission_id)` puts the
invention through the same prototype/gate/proposal pipeline →
`prove_mission(mission_id, candidate)` scores on held-out cases and
only calls it **surpassed** past benchmark + margin. Attempts are
recorded honestly (`not_yet` is a result, not a spin).

## Idle farm work

`idle_jobs()` emits labelled research/eval jobs using only core
`IDLE_CATEGORIES`: source scans (`prefetch`), re-evaluation and
benchmarks (`evals`), prototypes (`speculative`), assumption audits
(`learning`). Labels look like `idle:evals:tech_radar:benchmark:<id>`.
`submit_idle(farm)` hands cooperative generators to any
`submit_idle(work, category=, label=)` seam (VirtualCPUFarm / lane
executor), so radar work fills idle slices and yields instantly to
owner work. No busywork: every job scans, evaluates, prototypes,
audits or benchmarks.

## Wiring (integrator)

```python
from nomorals.tech_radar import TechRadarDepartment

dept = TechRadarDepartment(
    ledger_path="data/tech_radar.jsonl",     # durable memory
    prototype_fn=my_prototype_factory,        # (signal, eval) -> {"metrics": {...}}
    applier=my_self_provisioner,             # (proposal) -> receipt dict
)
dept.add_fetcher("mtproto-layers", fetch_mtproto_layers)
dept.add_fetcher("provider-releases", fetch_provider_releases)
dept.scan()                                  # or dept.submit_idle(farm)
```

Still to wire outside this package: real fetchers, a production
sandbox runner, the applier, department registration in the organ
registry/layers, and a command surface. None of those change the
organ's contract.

## Tests

`tests/test_wave17_tech_radar.py` — synthetic feeds only, no network:
MTProto capability triggers prototype + gates + proposal; stale and
contradicted assumptions flagged; failed eval not adopted; owner
override/veto; dedupe across ledger restarts; source errors surfaced;
be-first benchmark→invent→prove→surpass (with and without precedent);
idle jobs labelled and submittable.
small platform UX (e.g. WhatsApp status long-press right side = 2x playback speed) maps to Devon status viewing/posting + playback-speed controls.

Evolution velocity is an autonomy criterion: capability delta/day, stale assumptions, adoption lag; static = regression. "A system that stays where it was built at and calls itself autonomous doesn't even deserve been called a system not to talk of autonomy."

## Wave 19: idle scheduling entrypoints

`tech_radar/idle.py` + `TechRadarDepartment.idle_schedule() /
submit_idle_cycle(farm) / register_idle(scheduler, farm)` (also on
the radar): schedule specs wrapping current `idle_jobs()` with
cadences (scan 3600s prefetch, evaluate 1800s / benchmark 3600s
evals, prototype 7200s speculative, assumption audit 86400s
learning), all labelled/cooperative/preemptible for the farm idle
lane. Re-call `idle_schedule()` after scans — new signals add jobs.
Detail: `git history`.

## Parity surface (wave 266)

`GET/POST /v1/devon/tech-radar`,
`python -m nomorals.tech_radar <action>` and plain
`tech radar <verb>` delegate to `nomorals.tech_radar.query` —
catalog reads paged and create-nothing (counts only), scoped
reads/writes POST-only behind tenant+owner,
garbage/`"false"`/bare-string/falsy-zero types named (producer
budget 0 = owner-unlimited, trust 0 honoured), local producer
scan is code-side with no network and live fetch stays opt-in
owner-enabled code-surface, registered assumptions/signals replay
from the durable ledger, symlinked/corrupt ledger
refused/unavailable and never emptied (scoped `store` names the
damage). No brain-tool surface exists for this organ; none was
invented.

Tests: `tests/test_tech_radar_query.py` (wave 266) plus the
wave-17/22/23/24/32 radar suites.
