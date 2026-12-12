# Agents + Autonomy + Agency + Cognition

The AGI core: how Devon thinks, acts on her own, delegates to teams,
and improves herself. Four autonomy stacks, one canonical owner per
responsibility, everything else delegating — nothing deleted, every
working capability kept.

## The four stacks (and who owns what)

| Stack | Owns | Clock |
|---|---|---|
| `nomorals/agency/` | Initiative lifecycle: durable backlog, rotation over core systems, maker-checker completion gate, expansion systems, source health | 30m durable shift job |
| `nomorals/autonomy/` | Sensing: idle, presence/patterns, weakness detection, unified durable missions, why-ledger, budget/rhythm/preemption | idle events + 5m unified driver + 30m heartbeat |
| `nomorals/agents/autonomy.py` (`AutonomyAgent`) | Proactive partner messaging: strategies, safety vetoes, `/mode off\|suggest\|auto`, `/proposals` | heartbeat (job/thread) |
| `nomorals/agents/cognition.py` (`CognitiveLoop`) | Goals drive, improvement cycle, personal-model training, watchers; `ModelBudget` (the real budget meter) | durable job, adaptive interval |

Canonical seams (unify by delegation, never duplicate):

- **Clock:** the live `agents/scheduler.py` job table. Unified missions,
  agency rotation, cognitive loop are tenants of it.
- **Budget:** `cognition.ModelBudget` meters model spend;
  `autonomy.BudgetGovernor` delegates check/track_spend to it and
  unified firings record spend, so the gate actually binds.
- **Explanation:** `autonomy.why.WhyStore` — agency shift, cognitive
  tick, presence surface, AutonomyAgent send, and organ-bus routes each
  emit one why-entry. `nm why` / brain tool `why` answers for all four.
- **Organ bus:** `nomorals/organs.py` (SQLite) is canonical;
  `organs_bus.PersistedBus` is its at-least-once backend option
  (`NM_ORGAN_BUS_MODE=sqlite|persisted|both`). `__organ_bus_drain__`
  (every 5m) drains `brain` and `scheduler` destinations:
  `gap.answered` → weakness proposal record, immune → notifier,
  `weakness.sandbox_build` → upgrade-queue ticket. Bounded retry then
  dead-letter; nothing accumulates unconsumed.
- **Presence delivery:** pending surfaces are delivered through the
  notifier seam respecting interruptibility/cooldowns, marked exactly
  once, feedback recorded — the loop presence designed is closed.

## Brain / body

- **Owner grant:** `tools.registry_default_grant=context` (default) —
  a call with no explicit capabilities inherits the context's grant
  (Devon's own body). Modes `none|all|explicit|context`; bare registry
  with no context stays deny-closed. Non-owner turns keep the explicit
  restricted grant. Nested calls inherit, never widen.
- **Sub-agents:** roster (planner/implementer/reviewer/tester/
  refactorer/dep_hunter/api_designer) always receives the context
  router + project root, via `subagent_run`, `subagent_team` (parallel
  fused result), and `DelegationManager` async spawn.
- **Small model per role:** `RoleSpec.model/tier/task_kind`;
  precedence `NM_SUBAGENT_MODELS/TIERS` → `NM_ROLE_MODELS/TIERS` →
  spec defaults (critic/tester/verifier small tier). Broker task kinds
  include `tool_loop`, `plan`, and every roster role;
  `BrokerConstraints.preferred_model` wins after a pinned primary.
- **Orchestrator:** all RoleSpec roles resolve in production; a
  no-handler step is a named failure, never a silent success.

## Cognition package (`nomorals/cognition/`)

Trajectory learning loop is closed: router attempts → trajectory rows
→ broker success-rate steering + hourly calibration (abstention
thresholds) + failure loop (cluster → sandbox-checked proposal).
Inspection surface, three faces over the same dispatch:

- Brain tool `cognition` — overview|failures|calibration|thresholds|
  trajectories|thinking|abstention|lessons|proposals|proposal_approve|
  weakness_approve|congestion|logistics|distill|golden_run|
  mission_health|braineval_feed
- Chat `/cognition …`, `/agency …`, `/autonomy …`, `/braineval …`
  (designed panels, copyable commands, corresponding buttons, Home)
- CLI `nm cognition …`, `nm agency …`, `nm autonomy …`, `nm why …`

## Self-improvement seams (evaluator-gated, staged, rollback-able)

Mining basis: Reflexion (verbal lessons from failure), ACE
(generator/reflector/curator delta playbook), Voyager (verified skill
library) — and the hard lesson that the evaluator decides whether the
loop works, so every apply path is sandbox/test/benchmark gated.

- **Failure loop:** proposals surface at `/cognition proposals`;
  approve → sandbox re-check → upgrade-queue ticket.
  `failure_loop_apply_mode=approval` (default) | `autonomous` | `off`.
- **Weakness approve:** records a proposal from evidence if none
  exists, enqueues an upgrade ticket — approval starts the build.
- **Improvement loop / skill evolution:** `improvement.mode`
  approval (default) | autonomous (test + benchmark gate, auto-revert
  on regression) | off. Braineval scores feed improvement dimensions;
  golden missions run weekly, regressions file weaknesses.
- **Abstention feedback:** gate decisions (answered/abstained,
  confidence, threshold) recorded as trajectory rows in their own
  slice, inspectable via `/cognition abstention`.

## Missions

Brain tool `mission` does durable start|status|list|pause|resume|cancel
(portfolio plan|next kept); bare `/mission <goal>` creates and starts.
Weekly golden-mission regression job + mission-health self-heal job
(reconcile, stale-running, failed → weakness), intervals configurable,
0 = off.

## Caps

No hard caps: subagent files, swarm/fanout/workflow/delegation workers,
orchestrator steps, tool-loop iterations/calls, agency shift turns
(core and expansion separately — expansion can no longer be starved),
rotation share, presence cooldowns, idle thresholds are all settings
knobs, **0 = unlimited** where a cap existed. Timeouts keep sane
defaults and accept 0 = unlimited. See `core/config.py` (`agents`,
`agency`, `autonomy`, `cognition`, `partner.tool_loop_*` sections) and
`autonomy/knobs.py` env fallbacks (`NM_<KNOB>`).

## Try it

```
/cognition
/cognition failures
/cognition proposals
/agency status
/autonomy status
/braineval status
/mission <a goal in your own words>
```
CLI: `nm cognition failures`, `nm agency status`, `nm why`,
`nm autonomy tick`. Ask Devon to spawn a sub-agent team or start a
mission herself — she has the tools and the grant to use them.
