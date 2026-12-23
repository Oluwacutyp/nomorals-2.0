# anime — the anime & manga department

Anime/manga intelligence as a complete corporation, not a pile
of modules: AniList + Jikan record sources, character/staff/
studio lookup, episodes, schedules, rankings, recommendations,
quotes, the unified picture pool, trace.moe frame identification,
per-person favorites and the runtime source registry — with a
specialist registry, parallel pipeline lanes, learning/evolution,
metrics, doctor and standalone proof around them.

## Surface

- Python API: `from nomorals.anime import AnimeService, Outcome,
  AniListClient, JikanClient, ...` (specialists, eager) plus
  department names loaded lazily: `AnimePipeline, lookup,
  search_many, build_service, build_synthetic_service,
  SyntheticTransport, department_status, doctor, learning_stats,
  metrics, qa_self_check, self_test, speed_proof`.
- Tool: `anime` with existing actions `title | character |
  staff | studio | cast | episodes | trailer | streaming |
  review | next | recommend | top | popular | trending | airing |
  upcoming | season | random | quote | picture | identify |
  favorites | genres | genre | open`, plus department actions
  specified in `department.TOOL_SPEC` for the coordinator to
  wire: `department_status | health | metrics | learning |
  capabilities | qa | demo | speed_proof | search | batch_search`
  (handler `nomorals.anime.department.run_anime_department`).
  `anime_department` tool: `health | metrics | learning | qa`.
- CLI / standalone: `python -m nomorals.anime
  [doctor|capabilities|search TEXT|batch|stats|self-test|demo|
  speed-proof|status|qa]` — synthetic transport, labeled
  synthetic, no network.

## Specialists

Records/model, AniList source, Jikan source, quotes, image
pools, trace identification, transport, service, favorites,
registered sources, presentation, pipeline operations,
learning-evolution, quality assurance. The registry in
`department.py` declares each unit's capabilities, backend chain,
entry point and owned modules; QA verifies every capability and
every module in the package is owned.

## Speed / lanes

Batch lookup fans out on priority lanes
(`core.lanes.PriorityLaneExecutor`): independent groups/queries
in parallel, per-key FIFO (one chat never overlaps itself), a
reserved owner-interactive lane background batches can never
starve, aging, backpressure. Single-title detail + MAL
cross-check run as parallel stages. `NM_ANIME_WORKERS` /
`NM_ANIME_OWNER_RESERVE` are unlimited owner overrides.
Capability is invariant across profiles — same lookups on Termux
as on a workstation; only lane width adapts.

## Learning

Every outcome — success AND failure — records into
`core.department_learning.record_outcome("anime", ...)` under
its true label (errored=failure, denied=access-path, stale=
failure, permission never success); `learning_stats()` consumes
stats + evolution targets back. Fail-open: learning never breaks
a lookup. Owner can disable with `NM_ANIME_LEARNING=off`.

## State / recovery

Durable stores stay the truth: favorites (SQLite), source
registry (JSON, atomic unique-tmp saves, corrupt-file
quarantine, health journal with stand-down/disable), per-chat
result cache (thread-safe, expired lists pruned). Circuit
breakers + retry/backoff + honest fallback chains guard the
injectable seams (AniList, Jikan, animechan, image pools,
trace.moe); synthetic fixture answers are always labeled
synthetic, never blurred into live records.

Truly free: nothing filters or moralises what the owner looks
up, saves or pictures; controls are owner sovereignty and
reliability.
