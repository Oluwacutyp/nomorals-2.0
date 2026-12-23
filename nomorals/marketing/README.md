# marketing — the marketing department

AEO/GEO visibility, self-hosted send, content briefs, competitor
intel and ad-spend guardrails as a complete corporation, not a pile
of modules: specialist registry covering every module, parallel
pipeline lanes, learning/evolution, metrics, doctor and standalone
proof around them.

## Surface

- Python API: `from nomorals.marketing.department import
  aeo_track, send_drain, guardrails_evaluate, campaign_plan,
  competitor_analyze_many, brief_build_many, content_score_many,
  ticks_parallel, MarketingPipeline, department_status, doctor,
  learning_stats, metrics, qa_self_check, self_test, speed_proof`
  (specialist names stay on the package `__init__`).
- Chat: `/aeo` `/send` `/brief` `/content` `/guardrails`
  `/competitor`.
- Tool: `marketing` with existing actions `status | aeo | send |
  send-queue | brief | content | guardrails | competitor | help`,
  plus department actions in `department.TOOL_SPEC` for the
  coordinator to wire: `department_status | health | metrics |
  learning | capabilities | qa | demo | speed_proof` (handler
  `nomorals.marketing.department.run_marketing_department`), and
  the `marketing_department` tool (`health|metrics|learning|qa`).
- CLI / standalone: `python -m nomorals.marketing
  [doctor|capabilities|aeo BRAND|batch|stats|self-test|demo|
  speed-proof|status|qa]` — synthetic seams, nothing sent.

## Specialists

AEO visibility (parallel prompt × engine fan-out + cross-checks),
send engine (parallel claimed drain, rate reservations), content
briefs, competitor intel, ad guardrails (parallel metric prefetch,
ordered evaluation), scheduler jobs, limits knobs, failure ledger,
standalone status, brain tool, pipeline, learning-evolution, QA.
The registry in `department.py` declares each unit's capabilities,
backend chain and entry point; QA verifies every capability is
owned and every module covered.

## Speed / lanes

Department work fans out on priority lanes
(`core.lanes.PriorityLaneExecutor`): independent brands/accounts/
topics in parallel, per-key FIFO (one brand/account/provider never
overlaps itself), a reserved owner-interactive lane background
ticks can never starve, aging, backpressure. Inside the
specialists: AEO engine calls + cross-checks parallel
(`NM_MARKETING_AEO_WORKERS`), send attempts parallel with atomic
claims + rate reservations (`NM_MARKETING_SEND_WORKERS`; native
claims also fix concurrent-drain double-send), guardrail metrics
prefetched parallel (`NM_MARKETING_GUARDRAIL_WORKERS`), the three
scheduler ticks run concurrently via `ticks_parallel`.
`NM_MARKETING_WORKERS` / `NM_MARKETING_OWNER_RESERVE` are unlimited
owner overrides. Capability is invariant across profiles — same
department on Termux as on a workstation; only lane width adapts.

## Learning

Every outcome — success AND failure — records into
`core.department_learning.record_outcome("marketing", ...)` under
its true label (errored=failure, denied=access-path, stale=
failure, permission never success); `learning_stats()` consumes
stats + evolution targets back. Fail-open: learning never breaks a
campaign flow. Owner can disable with `NM_MARKETING_LEARNING=off`.

## State / recovery

Durable stores stay the truth (AEO reports, send queue, briefs,
competitor snapshots, guardrail rules/audit; SQLite WAL +
busy-timeout, thread-safe, or the document-store seam). Circuit
breakers + retry/backoff + honest fallback chains guard the
injectable seams (engine caller, scrape, metrics, sender); no
backend is a named absence — the queue waits, answers are never
fabricated, actions report not-executed.

Truly free: nothing filters or moralises what the owner markets or
sends; controls are owner sovereignty (mandates, owner-configured
rate/warmup protection), reliability and honest reporting.

- **Wave 11B**: `0` = unlimited now means a lane per item in AEO
  fan-out, send drain and guardrail evaluation (it collapsed to
  serial); guardrail `preview()` prefetches metrics in parallel,
  deduplicated per adset, exactly like `evaluate()`.
- **Wave 12E**: the `marketing` brain tool learns true-label
  (send gate = denied, crash = errored, ok=False = failure).
  Docs: `docs/MARKETING_DEPARTMENT.md`.
