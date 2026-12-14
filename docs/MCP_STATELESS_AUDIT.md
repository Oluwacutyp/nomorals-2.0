# MCP stateless audit — 2026-07-28 + Dec-11 reference servers

Branch: `feat/mcp-stateless` (base: origin/main `e39a7b9`).
Date: 2026-12-13. Spec verified live against the official
modelcontextprotocol spec site and the Dec-11 reference-server
releases (fetch v2.8.0, filesystem 2.4.3, git 2026.12.11); the
census was read first and every claim below was checked against
the code, not taken on trust.

## 1. What was incompatible (server as found on origin/main)

The server spoke only protocol 2025-11-25, session-based:

| Gap vs 2026-07-28 | As found |
|---|---|
| `server/discover` | `-32601` (unknown method) |
| Stateless requests (no `initialize`, no session) | refused — every method needed a session |
| `resultType` on results | absent |
| `serverInfo` in result `_meta` | absent |
| `ttlMs` / `cacheScope` on list/read results | absent |
| `initialize` / `ping` / `logging/setLevel` / `resources/subscribe` | implemented — all removed in 2026-07-28 |
| Server→client requests (`elicitation/create`) | the only confirmation path — removed in 2026-07-28 |
| `subscriptions/listen` | absent |
| Streamable-HTTP headers (`MCP-Protocol-Version`, `Mcp-Method`, `Mcp-Name`) | not validated; unknown version answered `-32600` |
| GET / DELETE without a session | 404, not 405 |
| `Mcp-Session-Id` | required/validated on every HTTP request |
| Unknown resource | `-32002` in all eras (spec now says `-32602`) |
| New error codes `-32020` / `-32021` / `-32022` | absent |

Preserved as-is: grant filtering and security boundaries (the same
Principal/capability model — memory reads `mem.read`, writes
`mem.write`, per-tool registry gating, `tools/list` shows only what
the grant may call), deterministic `tools/list` order, pagination,
progress/cancellation, completion, prompts, resources, legacy
`initialize` negotiation, legacy GET stream and DELETE termination,
Origin validation, lazy context boot.

## 2. What changed

`nomorals/api/mcp_server.py` (~700 lines added/changed):

- **Dual-era dispatch** (`mcp.server_legacy_mode = auto|modern|legacy`,
  default `auto`). Era is decided per request from the body's
  `_meta` (a `_meta` carrying `protocolVersion` or
  `clientCapabilities` is modern; a `_meta` with only a
  `progressToken` stays legacy), a modern-only method, or the
  transport header. `modern` refuses all legacy methods; `legacy`
  serves only the old era.
- **Modern `_meta` validation**: `protocolVersion` and
  `clientCapabilities` are required on every stateless request
  (missing → `-32602`); unknown version → `UnsupportedProtocolVersion`
  (`-32022`) with `{supported, requested}`; bad `logLevel` → `-32602`.
- **Ephemeral sessions**: a modern request gets a per-request
  session (client info/caps/log level from `_meta`) that is never
  registered, so no session id is ever issued or needed. Legacy
  requests keep the connection/HTTP session.
- **`server/discover`**: `{resultType: "complete",
  supportedVersions: ["2026-07-28"], capabilities, instructions,
  ttlMs, cacheScope: "public", _meta.serverInfo}`.
- **Result stamping**: every modern result gets `resultType`
  (`complete` unless the handler set `input_required`) and
  `serverInfo` in `_meta`; the five cacheable list/read results
  add `ttlMs` (default 60,000 ms, `mcp.server_list_ttl_ms`) and
  `cacheScope: "private"` (grant-filtered, per-principal).
- **Removed methods** in the modern era answer `-32601` with a
  pointer to the replacement (`initialize` → `server/discover`,
  `logging/setLevel` → `_meta.logLevel`,
  `resources/subscribe` → `subscriptions/listen`). Never fake success.
- **MRTR elicitation (SEP-2322)**: a confirm-required `tools/call`
  whose client declared `elicitation` answers `input_required`
  with an `elicitation/create` request and a signed `requestState`;
  the client retries with a new id, `inputResponses` and the echoed
  state. State is HMAC-SHA256 over `tool + args digest + principal +
  expiry + nonce` (`mcp.server_request_state_key` or
  `NM_MCP_REQUEST_STATE_KEY`, else a random per-process key;
  `mcp.server_mrtr_ttl_s`, default 300 s). Tampered/expired/mismatched
  state is never trusted — the server re-asks instead of erroring.
  Decline/cancel → no token → the registry refuses honestly. A
  client that did not declare `elicitation` gets
  `MissingRequiredClientCapability` (`-32021`) with
  `data.requiredCapabilities`. Server→client requests are refused
  in the modern era (`_server_request` raises).
- **`subscriptions/listen`**: subscription id IS the request id;
  the acknowledgement frame is sent first, then the transport
  (stdio / Streamable-HTTP SSE) drains the subscription queue.
  Only the requested notification types are ever delivered, each
  tagged with the subscription id in `params._meta`. The result
  (`resultType: "complete"`) is sent only on a graceful server-side
  teardown (`close_subscription`); an abrupt transport close ends
  the stream with no result, as the spec allows. The buffered
  router path cannot stream and says so (`-32603` with the reason).
- **HTTP transport**: `MCP-Protocol-Version` accepts `2026-07-28`
  plus the legacy versions; an unknown version is `-32022` (HTTP
  400). Modern POSTs validate the three headers (mismatch →
  `-32020`, HTTP 400). GET/DELETE without a `Mcp-Session-Id` are
  405 with `Allow: POST`. A presented session id is ignored
  entirely on modern requests. Legacy flow (initialize → session
  header → GET stream → DELETE 204) is unchanged.
- **Resource-not-found**: `-32002` legacy, `-32602` modern.
- `status()` / `server_info()` now report the modern version,
  the legacy mode, and the subscription count.

`nomorals/core/config.py`: `mcp.server_legacy_mode`,
`mcp.server_list_ttl_ms`, `mcp.server_request_state_key`,
`mcp.server_mrtr_ttl_s`; `tools.fetch_max_body_bytes`,
`tools.fetch_max_decompressed_bytes`, `tools.fetch_page_deadline_s`,
`tools.fetch_max_concurrent_extractions`.

## 3. Dec-11 reference-server changes — applicability

| Upstream change | Devon equivalent | Verdict |
|---|---|---|
| fetch: bound encoded bytes (5 MiB + 64 KiB past), 60 s/page deadline, max 4 concurrent extractions (GHSA-hv7x-73r7-c6pf) | `tools/web.py` `web_fetch`/`web_extract`, `research/pipeline.py`, `research/extraction.py`, `core/http.py` | **PARTIAL → FIXED.** The cap machinery existed (`HttpClient(max_body_bytes, max_decompressed_bytes)`) but ran at 0 (unlimited) on the fetch path, and the scholarly fetchers read unboundedly. Now wired: fetch/search/extraction clients carry the bounds; one 60 s deadline covers fetch + simplification; research extractions cap at 4 (configurable, 0 = no cap). |
| filesystem: rename TOCTOU vs read-only dirs; check dir + parents by real path (GHSA-xchx-7969-4mm4) | `tools/filesystem.py` `safe_path` / `safe_open` | **NOT APPLICABLE.** There is no read-only-directory concept anywhere in Devon — no `read_only_dirs`, no allowed-dirs list — so there is nothing to bypass. Containment already uses resolved real paths including parents. Adjacent note, not fixed here: every write tool is check-then-use (`safe_path` + plain `open`) and `safe_open` (O_NOFOLLOW + fd revalidation) has zero callers; if a read-only-directory feature is ever added it must be built on `safe_open`, not on `safe_path`. |
| git: drop hostile-repo hardening, keep model guards (outside `--repository`, option injection, credentials) | `tools/git.py`, `agents/fleet.py` | **PARTIAL → FIXED (kept guards).** The relaxation already matched (no config/hooks/contents blocking; Git's own `safe.directory` is the boundary; no credential args exist). The two kept defences were missing and are now in: `_reject_option` refuses any model-supplied `ref` (`git_diff`), `remote`/`branch` (`git_push`), or `revision` (fleet `_resolve_revision`) starting with `-`. No outside-`--repository` containment was added: Devon has no configured allowed-repo list, and the operator-supplied `repo=` is the boundary — the same shape as upstream's operator-configured `--repository`. |

Security-bounds default decision (disclosed, not buried): the
fetch bounds ship ON with the upstream defaults (5 MiB + 64 KiB
encoded, 5 MiB decoded, 60 s, 4 concurrent). This is the one place
this branch departs from "unlimited as the default": an unbounded
fetch from an arbitrary URL is a decompression-bomb hole, and a
safe default with a documented 0 = unlimited opt-out is the honest
engineering choice. Every bound is user-configurable; set any of
them to 0 to restore unbounded behaviour.

## 4. Verification

- `tests/test_mcp_stateless.py` — 43 new tests, all passing:
  discover, `_meta` validation, result stamping, removed methods,
  era routing, resource-not-found by era, MRTR round-trip
  (accept/decline/tampered-state/args-binding/no-capability),
  requestState sign/verify, subscriptions/listen filter discipline,
  HTTP header validation, session handling, legacy/modern modes,
  fetch caps/deadline/concurrency, git option injection.
- Existing MCP suites re-run with the final code:
  `test_mcp_server.py`, `test_api_mcp_server_failures.py`,
  `test_mcp_universal.py`, `test_mcp_client.py`,
  `test_api_sweep.py` (MCP parts), `test_mcp_client_batch2.py`.
  Two pre-existing tests pinned the old meaning of
  `MCP_PROTOCOL_VERSION` (now the modern version) and were updated
  to `LEGACY_PROTOCOL_VERSION` — the behaviour they assert
  (unknown/newer version falls back to the legacy default) is
  unchanged.
- `scripts/mcp_proof.py` — one-run harness (stdio + real local
  Streamable HTTP, isolated NM_HOME): 12 stdio checks (S1–S12) and
  12 HTTP checks (H1–H12). Run it on the user's box; it prints the
  exact client config for Claude Desktop / Cursor.
- Boot check: `python -m nomorals.api.mcp_server --stdio --mode
  memory` answers `server/discover` and `tools/list` with no
  initialize (verified live); full boot check in isolated NM_HOME
  is part of the harness run.

## 5. What this does NOT prove

- **Outside-host connection.** No Claude Desktop / Cursor / Cline
  has connected yet — that needs the user's Windows box and the
  try-it steps in the harness output. The harness proves the server
  speaks the protocol correctly here; it does not claim external
  proof.
- **The filesystem TOCTOU adjacent gap** (see §3): recorded, not
  fixed — no read-only dirs exist to protect, and the fix belongs
  to a filesystem round, not this branch.
- **Multi-instance MRTR**: with the default random per-process
  requestState key, a retry landing on a different instance fails
  verification and is re-asked (safe, just an extra round-trip).
  Set `mcp.server_request_state_key` for multi-instance deploys.
