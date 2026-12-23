# builders_proxy department (wave 5)

`nomorals.builders_proxy` grew from a single-file reverse proxy
into a complete department package. Import compatibility is
exact: `import nomorals.builders_proxy`, every original name, and
the detached launch `python -m nomorals.builders_proxy
--listen … --backend …` are unchanged (the original module is the
package `__init__`); `python -m nomorals.builders_proxy
demo|doctor|health|json` is the new department surface.

Corporation (`nomorals/builders_proxy/department.py`): specialists
registry, `RouteTable` longest-prefix multi-backend routing with
per-route policy, per-backend `CircuitBreaker`, `ProxySupervisor`
watchdog with restart backoff, `DeploymentStore` durable registry
(atomic JSON, schema v1, v0 migration, corrupt quarantine +
rebuild), parallel health/TLS probe lanes (profile-aware runtime
tune sizing, `NM_BUILDERS_PROXY_WORKERS` owner override unlimited,
per-key ordering, backpressure), metrics/health, QA gate, and
department learning via `core.department_learning.record_outcome`
on success **and** failure under true labels (hot proxy actions
rate-limited into the shared ledger, local metrics exact).

Traffic department (`nomorals/builders_proxy/traffic/`):
`BackendPool` load balancing (round-robin/weighted canary/
least-connections/sticky/random, drain + health), owner-set
`TrafficPolicy` (token-bucket rate limit, CIDR allow/deny,
basic/bearer auth, CORS, header/redirect rules; owner override
unlimited), and `AccessJournal` durable JSONL access log with
rotation, corrupt-line recovery and latency/error aggregates —
all wired into `make_routed_handler(pools=, policies=, journal=)`,
health, QA and the `builders_proxy_traffic` tool verb.

Speed: per-connection proxy threads (no head-of-line wait, no starving
behind one slow backend), idempotent retry with backoff
(opt-in `--retries`, historic single-attempt default preserved),
parallel probes proven against serial on the same slow targets in
the standalone proof. Capability is profile-invariant; only lane
width adapts. Nothing gates or filters the owner's deployments.

Proof: `python -m nomorals.builders_proxy demo`;
tests: `tests/test_wave5_builders_proxy.py`,
`tests/test_wave14_builders_proxy_*.py`.
