# API department

Every surface of the system. Specialists: `server` (threaded HTTP,
principals/capability grants, rate limiting, CORS, RFC 9457),
`mcp_server` (MCP modern + legacy eras, stdio + streamable HTTP;
stdio and batch dispatch on priority lanes — ping/initialize/cancel
ride the reserved interactive lane, same-tool calls keep FIFO,
subscription queues are bounded drop-oldest with counted drops),
`acp` (Agent Client Protocol; stdio/batch concurrent on shared
lanes, per-session FIFO so `session/cancel` is never blocked behind
the prompt it cancels), `control_routes`, `vision_routes`, `surface` (human markdown docs
generated from the live route table, docs-coverage QA naming
handler-name fallbacks undocumented, public-route audit, drift
detection, parallel render/QA many; served at `GET /api/docs`
and `GET /api/surface-qa`), and
`devon_endpoints` (standalone `/v1` service; async jobs on lanes,
terminal job states are final, orphaned queued/running jobs are
recovered as failed on restart, every dispatch learns into the api
department under its true label).

Corporation organ: `nomorals/api/department.py` — route catalog +
OpenAPI 3.1 from the live table, route-table QA, principal audit
(never token values), parallel `dispatch_batch`, metrics,
department learning (2xx/3xx success, 401/402/403/429 denied =
access-path, other 4xx failure, 5xx errored), `ApiLedger` snapshot
with migration + quarantine, health/doctor, tool spec
(`api_department`).

Standalone (fake context, no socket/network/credentials):

    python -m nomorals.api demo|doctor|health|json

Standalone surface proof: `python -m nomorals.api.surface demo|doctor|health`
