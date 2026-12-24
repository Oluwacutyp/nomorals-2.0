# Wave 48 — Latency department: 31ms-class ping, never a timeout weakness (builder B)

`nomorals/core/wave48_latency.py` + `tests/test_wave48_latency.py`.
No shared registry, README, suite-runtime or census file edited;
nothing pushed. Core (L1), **stdlib only, imports nothing from
`nomorals`** — every layer may import it downward and it cannot form
a cycle (pinned by an AST test). Transports and clocks are injected;
no network anywhere in the module or its tests.

## The bar

Two halves of one discipline:

1. **Devon ping is 31ms-class** — the segment Devon owns (receipt →
   reply composed: inbound queue + processing + compose) lands
   inside `PING_TARGET_MS = 31`. Platform transit is measured and
   shown, but never counted for or against Devon, and never used to
   flatter or inflate the number.
2. **A timeout is never a weakness** — deadline expiry is a signal
   to switch strategy (hedge another route, serve a disclosed
   fallback, shed background work, escalate), never a bare
   `TimeoutError` as the final answer and never "fix it with a
   bigger timeout". The root cause is classified from stage
   evidence so the fix lands on the queue, the provider tail, or
   the lock.

## Honest ping breakdown

`ping_breakdown(arrived=…, meta=…, composed_at=…, sent_at=…)`
consumes the stamps the runtime already takes (platform `ts`,
`meta['received_at']` from `on_message`, `meta['process_at']` from
`_process_inner`) — no new stamping needed for the integrator seam
in `runtime_meta._control_ping`. Rules:

- A missing/zero stamp renders **not stamped**; the verdict is
  `unmeasurable`. Nothing is estimated or invented.
- A negative segment is **clock skew** between platform and local
  clocks, reported as skew — never clamped to zero.
- The verdict (`31ms-class` / `over-target` / `unmeasurable` /
  `clock-skew`) judges only the controllable segment, and
  `dominant_stage` names whether queue wait or processing ate it.

```
🏓 pong — this message's journey:
· transit: 400ms (platform → Devon, not Devon's budget)
· inbound queue: 10ms
· processing + compose: 18ms
· send handoff: 2.0ms
· controllable: 28ms vs 31ms target — 31ms-class
· end to end: 430ms
```

(That example is the synthetic self-proof fixture, labelled as
such — live 31ms proof with Stephanie is still the real gate, as
always. The module makes the number honest and the budget
enforceable; it does not claim the live number.)

## Latency budget + deadline propagation

`LatencyBudget(total_ms, label, allocations)` is one monotonic
deadline. Children are slices of what *remains* (`child(fraction=…)`
/ `child(cap_ms=…)`), so a child can never outlive its parent; an
expired parent refuses to mint a child, with evidence. Default
stage allocations fund the queue deliberately little (10%) — if
work sits in a queue, that is the bug, not a stage to fund.
Cross-process hops propagate `x-deadline-remaining-ms` (remaining
time, not a meaningless foreign monotonic stamp), and
`from_headers` caps a peer's claim by local policy so no peer can
grant itself forever. Unbounded budgets (`0`, negative, `inf`) are
rejected at construction.

## Deadline-aware lanes

`DeadlineLaneQueue` is the planner beside `core.lanes`:

- **Interactive first** — owner work never waits behind background,
  however early the background deadline is.
- **EDF inside a lane, with aging** — earliest deadline first, and
  waiting pulls the effective deadline earlier (250ms credit per
  second waited by default), so long-deadline work is delayed under
  load, never starved forever.
- **Admission before the miss** — `assess()` names the strategy per
  job while it can still help: `run`, `hedge` (tight slack),
  `escalate` (interactive predicted late: parallelise, never drop),
  `shed_candidate` (background/idle that cannot land).
- **Shedding is disclosed and bounded** — `shed()` removes only
  infeasible background/idle jobs and returns them for requeue or
  reporting; interactive/standard jobs are never shed, however late.
- **`plan(workers=…)`** simulates dispatch and shows who lands late
  and by how much — the moment to hedge or add a worker, not a
  post-mortem.

## Hedged requests

`hedged_call` / `ahedged_call` race **different routes** (Telegram
Bot API vs MTProto vs userbot; WhatsApp routes; provider endpoints)
under one budget. This complements `core.retry.HedgingPolicy`,
which duplicates a single call; here each route is its own callable
and may accept a `CancellationToken`.

- Route 1 launches immediately; the next route launches only after
  the hedge delay — explicit, or `RouteLatencyTracker`'s measured
  tail (p95) for that route, clamped so the hedge itself still has
  budget to run in. No measurements yet: half the remaining budget,
  a stated default replaced by evidence.
- A fast failure launches the next route immediately instead of
  waiting out the delay.
- First success wins; losers are cancelled cooperatively (async:
  really cancelled). A thread that ignores its token keeps running
  detached and its late result is discarded — the attempt ledger
  says `cancelled`/`expired`, honestly.
- **Idempotency gate:** hedging non-idempotent work without an
  idempotency key is refused *before anything launches*. With a
  key, every route's token carries the same key downstream.
- Budget expiry raises `DeadlineExceeded` with the full attempt
  ledger attached — evidence for the strategy switch, not a bare
  timeout.

`RouteLatencyTracker` also ranks routes by measured p95 with an
error-rate penalty; unmeasured routes sort after measured ones
(unknown is not assumed fast). `RollingLatency` gives p50/p95/p99,
EWMA, and over-target fraction against the ping target.

## No-timeout-weakness execution

`run_deadline_aware(routes, budget=…, fallback=…)` is the contract
the user feels: routes race hedged; if the budget expires or every
route fails and a fallback exists (cached/stale answer, partial
result), it is served with `degraded=True` and a notice naming it
("serving last known answer — the live request ran past its
deadline; this may be stale"). Degradation is disclosed, never
passed off as fresh. Only with no fallback does failure raise —
carrying the ledger and causes. A bare timeout never reaches the
user while a usable answer existed.

## Timeout root-fix audit

`audit_source` / `audit_tree` statically hunt the shapes that
*cause* timeouts, each finding carrying root cause + root-fix
remediation (never a larger number — pinned by test):

| Kind | Shape |
|---|---|
| `unbounded_wait` | network/subprocess/`future.result()`/`queue.get()`/`thread.join()` with no timeout (module-level `requests`/`httpx` = high; session/client = medium "verify client-level deadline", since a constructor timeout is invisible statically) |
| `explicit_unbounded` | `timeout=None` — wait forever by declaration |
| `oversized_timeout` | multi-minute timeout hiding a hang instead of fixing it |
| `swallowed_timeout` | `except TimeoutError: pass` — evidence and answer deleted |
| `blocking_in_async` | `time.sleep` inside `async def` stalls every conversation on the loop |
| `unbounded_retry` | `while True` + sleep with no deadline/attempt cap |

Conservative by design: a variable timeout is accepted (the
caller's budget to prove), dict-shaped `.get()` reads and
`asyncio` `Task.result()` (never blocks) are not flagged, and a
positional timeout counts. Findings are shapes to verify, not
proof of a live hang.

Run against `nomorals/core` at build time: **5 medium findings, no
high** — `department_learning` writer-loop `queue.get()` (intended
blocking worker), `farm_executor` `future.result()` when the caller
chose `timeout=None`, `http.py` `client.request` (constructor
timeout exists; per-call budget would prove it), and two
`ratelimit.throttle()` loops that are unbounded by design and whose
callers therefore need budgets. That is the audit working as
intended: each one is a named decision, not a surprise.

`classify_timeout_incident(stage_ms, budget_ms=…)` does the same
for a live incident: the dominant stage names the fix (queue →
lanes/reserve/shed; provider → hedge at p95; lock → shard per
conversation; …). With no stage evidence the verdict is
`unmeasurable` and the action is instrumentation — never a guess
dressed as a diagnosis.

## Profile-aware, capability invariant

`profile_latency_tuning(kind, pressure=…)` adapts scheduling widths
only (hedge attempts 2 on termux/mobile/embedded → 4 on
workstation; lane worker widths likewise). Heavy pressure shrinks
background width only. The ping target and the capability dict
(deadline propagation, hedged routes, disclosed fallback, honest
breakdown, audit, interactive reserve) are **identical on every
profile and pressure** — a small machine schedules smarter; it does
not get a slower ping target or a lesser Devon. Unknown kinds fall
back to `pc` widths and say so in `profile_note`.

## Integrator seams (not wired here — three-file scope)

1. `runtime_meta._control_ping`: replace the hand-rolled lines with
   `ping_breakdown(arrived=message.ts, meta=message.meta,
   composed_at=time.time()).render()`; record
   `controllable_ms` into a `RollingLatency` for `/status` p95.
2. Command dispatch (`command_lanes` / `core.lanes`): submit with a
   `LatencyBudget` per command class (ping/help/list in the 31ms
   class), `DeadlineLaneQueue.assess()` for admission, shed only
   background.
3. Provider/route calls: `run_deadline_aware` over the surface's
   routes (Bot API + MTProto + userbot; WhatsApp routes) with the
   tracker fed by real attempts; fallback = disclosed cached answer
   where one exists.
4. CI/suite: `audit_tree("nomorals")` as a ratchet — new high
   findings fail; the existing medium shapes are the named backlog.

## Proof

- `python -m nomorals.core.wave48_latency` — self-proof (synthetic
  stamps labelled, real hedge race against sleeping fake routes,
  planted audit, profile invariant table).
- `tests/test_wave48_latency.py` — 44 tests, isolated venv, fake
  routes/clocks, no network: ping verdicts/skew/missing stamps,
  budget propagation/caps, EDF+aging, admission/shed/plan, hedge
  win/cancel/fast-fail/idempotency gate/ledger, disclosed fallback,
  audit shapes + false-positive guards, incident classification,
  capability invariant, stdlib-only layering AST pin.
- Not proven here, owed live: real `/ping` controllable segment on
  Stephanie's surfaces, and the integrator wiring above.
