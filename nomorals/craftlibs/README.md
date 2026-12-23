# craftlibs — the shared libraries department

The shared libraries as a complete corporation, not a pile of
modules: deterministic ZIP package codec, both noise engines,
the ai-core data model and provider seam (including `ai/spec`),
PDF primitives, i18n formatting, limits, parity and attribution
runners — with a specialist registry, parallel pipeline lanes,
learning/evolution, metrics, doctor and standalone proof around
them.

## Surface

- Python API: `from nomorals.craftlibs import ai, attribution,
  codec, i18n, noise, parity, pdf` (specialists, eager) plus
  department names loaded lazily: `CraftlibsPipeline, run_job,
  run_many, synthetic_jobs, codec_roundtrip, noise_sample,
  i18n_check, pdf_check, ai_check, parity_check,
  department_status, doctor, learning_stats, metrics,
  qa_self_check, self_test, speed_proof`.
- Tool: `craftlibs` with existing actions `noise | codec | pdf |
  i18n | ai | parity | attribution | status`, plus department
  actions specified in `department.TOOL_SPEC` for the
  coordinator to wire: `department_status | health | metrics |
  learning | capabilities | qa | demo | speed_proof | batch`
  (handler
  `nomorals.craftlibs.department.run_craftlibs_department`).
  `craftlibs_department` tool: `health | metrics | learning | qa`.
- CLI / standalone: `python -m nomorals.craftlibs
  [doctor|capabilities|codec|noise|i18n|ai|parity|attribution|
  batch|stats|self-test|demo|speed-proof|status|qa]` — synthetic
  jobs, no network.

## Specialists

Codec, noise, pdf, i18n, limits, parity, attribution, ai types,
ai request/jobs, ai providers, ai client, ai state, ai spec,
ai package, pipeline operations, learning-evolution, quality
assurance. The registry in `department.py` declares each unit's
capabilities, backend chain, entry point and owned modules; QA
verifies every capability and every module in the package
(`ai/` and `ai/spec/` included) is owned.

## Speed / lanes

Batch specialist jobs fan out on priority lanes
(`core.lanes.PriorityLaneExecutor`): independent jobs in
parallel, per-key FIFO, a reserved owner-interactive lane
background batches can never starve, aging, backpressure.
Parity cases and attribution hashing also run in parallel with
order preserved and identical verdicts. `NM_CRAFTLIBS_WORKERS` /
`NM_CRAFTLIBS_OWNER_RESERVE` are unlimited owner overrides;
library caps keep their `NM_CRAFTLIBS_*` knobs (0 = unlimited).
Capability is invariant across profiles; only lane width adapts.

## Learning

Every outcome — success AND failure — records into
`core.department_learning.record_outcome("craftlibs", ...)`
under its true label (errored=failure, denied=access-path,
stale=failure, permission never success); `learning_stats()`
consumes stats + evolution targets back. Fail-open: learning
never breaks a library call. Owner can disable with
`NM_CRAFTLIBS_LEARNING=off`.

## State / recovery

The libraries stay the truth: deterministic codec bytes (fixed
timestamps, canonical JSON, duplicate/total-expansion refusal),
parity/attribution TOML (missing fixture fails, never skips;
absent upstream clone skipped honestly), ai store/history files
with their own locking, thread-safe provider job state. Circuit
breakers + retry/backoff + honest fallbacks guard the
injectable seams (ai providers, parity/attribution runners).

Truly free: nothing filters or moralises what the owner encodes,
renders, formats or asks a provider; caps are protective parser
bounds with owner-unlimited overrides.
