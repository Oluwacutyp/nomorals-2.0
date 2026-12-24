# Wave 61 — drill guards live wiring

Wave 60 proved guard *designs* in a fake world; the guards were
reference config with no production caller. Wave 61 wires them live:

- `nomorals/anticipation/drill_wiring.py` — guard claim registry
  (every mechanism -> real module/symbol/department), fake-leg
  probes executing the real guard code, owner-scoped proof
  persistence (`$NM_HOME/state/anticipation/drill_proofs.json`,
  create-on-first-use, atomic, corrupt store quarantined), and
  `LiveDrillWiring.tick_slices()`: a cooperative labelled idle
  generator, profile-sized slices (tiny 3 / standard 6 / large 27),
  failed/never-drilled/stale proofs refreshed first, proof persisted
  per mechanism (preemption-safe).
- Production caller: `anticipation_idle_schedule()` now includes
  `anticipation_drill_guards` (evals, hourly), which the partner
  runtime already drives on the farm idle lane — off the hot path,
  owner lane never blocked. `AnticipationDepartment.drill_tick()`,
  `.guard_claims()`, and `.health()["drills"]` surface it.
- A claim is `proven` only when the reference drill discriminates
  AND the live probe holds with its clean case passing AND no known
  gap. Otherwise: `proven_with_gap` / `stale` / `failed` /
  `never_drilled`, named in `audit_claims()` with the settle-by.
- Failure learns with the true label `guard_failed`: engine prior
  boost + curriculum case + focused self-evolution curriculum.
  Clean pass learns nothing (no over-block, no prior inflation).

First full tick (fake legs, isolated): 15 proven, 12
proven_with_gap, 0 failed. Gaps are precise in `GUARD_CLAIMS`
(e.g. `social/chat/send_retry.py` builds a per-caller RetryBudget —
the exact weakening the drill catches; no per-dependency registry).

## Mapping

| mechanism | guard | live guard | department | gap |
|---|---|---|---|---|
| duplicate_delivery | idempotency | `nomorals.agents.partner.reply_claims.ReplyClaimLedger.claim` | agents/partner | gap |
| silent_drop | journal_receipts | `nomorals.storage.delivery_records.DeliveryRecordStore.stuck_transfers/abandoned_deliveries` | storage | — |
| partial_failure_fanout | fanout_ledger | `nomorals.storage.delivery_records.DeliveryRecordStore (per-leg transfer rows)` | storage | gap |
| cross_tenant_leak | tenant_scoped_keys | `nomorals.community.tenancy.TenantScope.get_by_key/put_by_key` | community | — |
| privacy_scope_widening | scope_check | `nomorals.context.scope.scoped_records/record_visible` | context | — |
| identity_confusion | principal_recheck | `nomorals.community.tenancy.resolve_principal + can` | community | — |
| confused_deputy | deputy_check | `nomorals.core.hijack_guard.check_write` | core | — |
| wedged_dependency | liveness_probe | `nomorals.core.progress.ProgressLedger (observed positions)` | core | gap |
| missing_assumed_artifact | create_on_first_use | `nomorals.anticipation.drill_wiring.ProofStore.ensure` | anticipation | — |
| stale_state_decision | revalidate_state | `nomorals.core.leases.LeaseStore.check (generation fencing)` | core | — |
| ordering_inversion | sequence_gate | `nomorals.core.lanes.PriorityLaneExecutor per-key FIFO` | core | — |
| retry_storm | retry_budget | `nomorals.core.retry.RetryBudget (shared instance)` | core | gap |
| false_success_ack | readback_verify | `nomorals.storage.delivery_records.DeliveryRecordStore.complete_transfer + receipt readback` | storage | — |
| clock_and_expiry_skew | monotonic_schedule | `nomorals.core.clock.SystemClock.monotonic/FakeClock` | core | gap |
| resource_exhaustion | bounded_queue | `nomorals.core.lanes.PriorityLaneExecutor max_pending/LaneFull + owner reserve` | core | — |
| schema_or_contract_drift | schema_validate | `nomorals.storage.schema.MigrationRunner checksum refusal` | storage | gap |
| race_window | atomic_claim | `nomorals.core.inflight.InflightRegistry.begin/run` | core | — |
| poison_input | intake_limits | `nomorals.core.decoder.Decoder compression guard` | core | gap |
| cascading_backpressure | lane_isolation | `nomorals.core.lanes.PriorityLaneExecutor per-lane bounds + INTERACTIVE reserve` | core | — |
| split_brain | epoch_fencing | `nomorals.core.leases.LeaseStore.acquire/check generations` | core | — |
| permission_drift | principal_recheck | `nomorals.community.tenancy.resolve_principal (platform status wins) + can` | community | — |
| irreversible_without_journal | journal_before_irreversible | `nomorals.storage.delivery_records.DeliveryRecordStore.begin_transfer (before send)` | storage | gap |
| silent_member_or_audience | audience_resolve | `nomorals.community.member_registry.CallableRosterAdapter/BotApiLimitedRosterAdapter` | community | — |
| deploy_half_applied | version_handshake | `nomorals.agents.partner.command_claims.claim_build_stamp/CLAIM_PROTOCOL_VERSION` | agents/partner | gap |
| quota_or_budget_cliff | quota_preflight | `nomorals.core.egress.EgressToken budgets` | core | gap |
| replay_after_restart | replay_ledger_check | `nomorals.agents.partner.command_claims.DurableCommandClaimLedger` | agents/partner | gap |
| wrong_recipient_resolution | stable_id_resolution | `nomorals.core.operations.OperationStore.resolve_operation (stable id, stale named)` | core | gap |

## Owed live proof

- Real runtime tick on Stephanie's host (idle ticker firing
  `anticipation_drill_guards`, proof file landing under NM_HOME).
- Durable claim ledgers (command_claims) and roster enumeration on
  real surfaces are probed via their in-memory/adapter legs only;
  live exactly-once/roster proof remains with Stephanie.
- Gap closures belong to owning departments (social retry budget,
  storage fanout resume, agents deploy handshake, core intake
  contract) — flagged in the registry, not silently claimed.
