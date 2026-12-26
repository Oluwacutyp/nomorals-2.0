# builders_proxy department

The deployment edge of nomorals: a real HTTP reverse proxy
(stdlib only) that keeps a built app's public URL alive after the
CLI turn exits, plus the complete corporation around it.

## Surface

- Proxy launch (unchanged detached-subprocess contract):
  `python -m nomorals.builders_proxy --backend 127.0.0.1:8002 --listen 0.0.0.0:9000 [--prefix /myapp] [--domain example.com] [--tls [--cert C --key K]] [--timeout S] [--retries N]`
- Department surface: `python -m nomorals.builders_proxy demo|doctor|health|json`
- Library: `import nomorals.builders_proxy` — `ReverseProxyHandler`,
  `run`, `main`, `ensure_self_signed_cert`, `verify_tls_cert`,
  `route_request`, `build_proxy_command`, `deploy_story`, plus the
  corporation surface (`RouteTable`, `CircuitBreaker`,
  `DeploymentStore`, `ProxySupervisor`, `probe_backend`,
  `parallel_probes`, `builders_proxy_health`, `builders_proxy_self_proof`, …).
- Tool hook: `register(registry)` in `department.py`
  (`builders_proxy_health` / `builders_proxy_route` /
  `builders_proxy_traffic` / `builders_proxy_probe`).

## Corporation

| Specialist | Responsibility |
|---|---|
| proxy | per-connection threaded handler, header/redirect rewriting, idempotent retry with backoff |
| routing | `RouteTable` longest-prefix multi-backend dispatch, per-route policy, routed handler |
| tls | termination, self-signed generation (cryptography → openssl), verify, expiry watch/renewal |
| deploy | command + story + verification checks, honest TLS notes |
| supervision | `ProxySupervisor` lifecycle + watchdog restart backoff, per-backend `CircuitBreaker` |
| state | `DeploymentStore` atomic JSON registry, schema v1, v0 migration, corrupt quarantine + rebuild |
| pipeline | parallel probe/TLS lanes, profile-aware sizing, per-key ordering, backpressure |
| metrics | per-action counters/latency/failures, health/status |
| learning | shared `core.department_learning.record_outcome`, success **and** failure, true labels |
| balancing | `traffic.BackendPool` round-robin/weighted/least-connections/sticky/random, drain, health, canary weights |
| policy | `traffic.TrafficPolicy` owner-set rate limit, IP lists, auth, CORS, header/redirect rules |
| journal | `traffic.AccessJournal` durable JSONL access log, rotation, corrupt-line recovery, aggregates |
| qa | `qa_self_check` gate + standalone proof (real localhost backend + proxy) |

## Speed / owner sovereignty

- The proxy is per-connection threaded: one slow backend never
  starves other connections or commands.
- Probes/verifications run on parallel lanes sized by the
  profile-aware runtime tune; `NM_BUILDERS_PROXY_WORKERS` or
  `workers=` overrides without limit (`0` = unlimited, sized to
  the work). Capability never shrinks with the profile — only
  lane width adapts. Fast never means design down.
- Timeouts/retries are owner-set with no ceiling. Nothing gates,
  filters or refuses the owner's deployments.

Standalone proof: `python -m nomorals.builders_proxy demo`
(routed multi-backend dispatch, 404 honesty, TLS, supervisor
restart, parallel-vs-serial probe timing, QA).

Parity surface (wave 286): `nomorals.builders_proxy.query` one
validated composition — catalog reads create nothing and launch/probe
nothing, route/deployment content and writes tenant+owner scoped
POST-only at `GET|POST /v1/devon/builders-proxy`,
`python -m nomorals.builders_proxy` CLI (proxy launch form and legacy
department verbs preserved), plain `builders_proxy <verb>`, brain
`builders_proxy_department` parity delegation. Tap walk:
`python -m nomorals.builders_proxy status` →
`python -m nomorals.builders_proxy specialists --limit 2` →
`python -m nomorals.builders_proxy breaker-check --failures 3 --threshold 2`.
Tested+pushed, not live-proven.
