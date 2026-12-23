# Partner department (wave-9 spine)

Partner is the spine every surface rides: brain, runtime loop,
group actors, command lanes, tool loop, reply guard, approvals,
and ~40 runtime specialist mixins. Wave-9 gave it the department
corporation around the specialists:
`nomorals/agents/partner/department.py`.

## What the audit found

- **No department-learning wiring at all.** Successes taught the
  shared learning organs nothing; failures reached only the local
  ledger. Worse, brain-gate *recovery* was journaled through
  `record_failure`, so naive wiring would have taught the system
  that recovering is failing.
- **Owner lane was a single worker.** "The owner is one person"
  ignored that the owner has many surfaces (multiple Telegram
  groups, multiple WhatsApp groups, DMs, console): one slow owner
  turn starved every other owner chat/command behind it.
- **Hung provider calls could hang process exit.**
  `_call_bounded` used a per-call `ThreadPoolExecutor`, whose
  threads are joined by `concurrent.futures`' atexit hook.
- No unified health/metrics/QA/doctor surface, no standalone proof.

## The department organ

- **Specialist registry** — 24 named sub-departments covering all
  56 modules and 53 capabilities; QA checks coverage against disk,
  so a new module without a specialist fails loudly.
- **Pipeline** — `PartnerPipeline` on priority lanes: per-chat
  FIFO, parallel across chats/groups/platforms, reserved
  owner-interactive lane, aging, backpressure. Group actors,
  command lanes and the conversation router remain the serving
  paths and share the same lane discipline.
- **Learning, true labels** — via
  `nomorals.core.department_learning.record_outcome("partner", …)`:
  errored = failure, denied = access-path slice (brain-gate hold,
  proposal denial), stale = failure, permission = grant only
  (never success; the send/work grades itself), recovery =
  success. Wired at: failure ledger (`record_failure(label=…)`
  default errored), brain gate (hold=denied, recovered=success),
  approvals (permission/denied/send outcome), pipeline turns.
  `learning_stats()` consumes stats + evolution targets back.
  Fail-open everywhere: learning never breaks a turn.
- **Sizing** — profile-aware lane widths, capability set identical
  on every profile (embedded→workstation). Owner pins
  `NM_PARTNER_WORKERS`, `NM_PARTNER_OWNER_WORKERS` win without
  limit (a pin of 1 is honoured; it is no longer the default).
  Owner pool floor is 2, scaling with profile/chat width.
- **Status** — `PartnerRuntime.status()` gained an additive
  `department` key (roster/sizing/learning verdict).

## Standalone proof

```sh
python -m nomorals.agents.partner.department self-test
python -m nomorals.agents.partner.department speed-proof
python -m nomorals.agents.partner.department fairness
# health|metrics|learning|qa|doctor|specialists|demo
```

Machinery-only fakes: no network, credentials, model calls, or
real traffic. Speed proof saturates the pipeline with slow group
turns + background work and measures owner wait, per-chat FIFO,
and group fairness.

## Surface spec (for the coordinator)

Registry/CLI wiring is the coordinator's; this department did not
edit the registry or cmdline dispatch.

- Tool: `partner_department`, entrypoint
  `nomorals.agents.partner.department.run_partner_department`,
  actions `health|metrics|learning|qa|doctor|specialists|
  self-test|speed-proof|fairness|demo`. Spec dict:
  `department.TOOL_SPEC`.
- Proposed CLI: `nm partner department <action>`.
- Env: `NM_PARTNER_WORKERS`, `NM_PARTNER_OWNER_WORKERS`.

Truly free: nothing here filters or gates what the owner directs
the partner to do or say; existing gates judge how work was
produced and whether the owner authorised it, and owner override
is preserved exactly.
