# property department (nomorals.property) — the rental property intelligence department

Nigerian rental intelligence as a complete corporation, not a pile
of modules: scam defence, verify-once rental passport, true cost,
DIY valuation, cross-listing identity — with a specialist registry,
parallel pipeline lanes, learning/evolution, metrics, doctor and
standalone proof around them.

## Surface

- Python API: `from nomorals.property import check_listing,
  estimate_value, true_cost, assess_listing, assess_many,
  PropertyPipeline, department_status, doctor, learning_stats,
  metrics, qa_self_check, self_test, speed_proof`
  (department names load lazily; specialist names are eager).
- Chat: `/scamcheck` `/value` `/valuepick` (anyone) ·
  `/passport` `/truecost` (owner-only).
- Tool: `property` with existing actions `scamcheck | passport |
  truecost | value | valuepick | status | help`, plus department
  actions specified in `department.TOOL_SPEC` for the coordinator
  to wire: `department_status | health | metrics | learning |
  capabilities | assess | batch_assess | cross_listing | qa |
  demo | speed_proof` (handler
  `nomorals.property.department.run_property_department`).
- CLI / standalone: `python -m nomorals.property
  [doctor|capabilities|assess TEXT|batch|stats|self-test|demo|
  speed-proof|status|qa]`.

## Specialists

Intake, scam-defence (seven checks), rental passport (KYC /
readiness), true-cost/affordability, valuation (range + comp
picker), cross-listing identity (one property, one passport),
pipeline operations, learning-evolution, quality assurance. The
registry in `department.py` declares each unit's capabilities,
backend chain and entry point; QA verifies every capability is
owned.

## Speed / lanes

Batch assessment fans out on priority lanes
(`core.lanes.PriorityLaneExecutor`): independent listings in
parallel, per-key FIFO (one chat/property never overlaps itself),
a reserved owner-interactive lane background batches can never
starve, aging, backpressure. Single-listing stages (scam /
true-cost / value) also run as parallel stages. Cross-listing pair
checks fan out; the union-find merge stays deterministic.
`NM_PROPERTY_WORKERS` / `NM_PROPERTY_OWNER_RESERVE` are unlimited
owner overrides. Capability is invariant across profiles — same
checks on Termux as on a workstation; only lane width adapts.

## Learning

Every outcome — success AND failure — records into
`core.department_learning.record_outcome("property", ...)` under
its true label (errored=failure, denied=access-path, stale=
failure, permission never success); `learning_stats()` consumes
stats + evolution targets back. Fail-open: learning never breaks a
tenant flow. Owner can disable with `NM_PROPERTY_LEARNING=off`.

## State / recovery

Durable stores stay the truth: scam seen-listings, rental
passport, value estimates (SQLite, WAL + busy-timeout, thread-safe
for the lanes), property passports (JSON, atomic save, corrupt-
file backup recovery). Circuit breakers + retry/backoff + honest
fallback chains guard the injectable seams (fetcher, comp source,
photo analyzer); seeded norms/comps are always labeled, never
blurred into live data.

Truly free: nothing filters or moralises what the owner checks or
rents; controls are owner sovereignty, reliability and anti-scam
defence. Estimates inform; the owner commits.
