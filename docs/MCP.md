# MCP in NoMorals 2.0 — both directions

Devon speaks the Model Context Protocol as a **server** (external
clients use her memory and tools) and as a **client** (she uses
external servers). One shared connection manager serves chat, brain,
hub, and CLI, so status is truthful and close really closes.

The server is dual-era (see `docs/MCP_STATELESS_AUDIT.md` for the
full audit):

- **Modern — protocol 2026-07-28, stateless (default).** No
  `initialize` handshake, no `Mcp-Session-Id`, no `ping`, no
  `logging/setLevel`, no `resources/subscribe`. Every request carries
  its version and capabilities in `params._meta`
  (`io.modelcontextprotocol/protocolVersion`,
  `io.modelcontextprotocol/clientCapabilities`); `server/discover`
  answers versions, capabilities and identity with no handshake.
  Every result carries `resultType` (`complete` or
  `input_required`) and `serverInfo` in `_meta`; cacheable list/read
  results carry `ttlMs`/`cacheScope`. Streamable HTTP requires the
  `MCP-Protocol-Version`, `Mcp-Method` and `Mcp-Name` headers;
  GET/DELETE answer 405; `Mcp-Session-Id` is ignored.
  Confirm-required tools answer `input_required` with an
  `elicitation/create` request and a signed `requestState`; the
  client retries with `inputResponses`. Change notifications flow
  through `subscriptions/listen`.
- **Legacy — 2025-11-25 down to 2024-11-05.** `initialize`
  negotiates, `Mcp-Session-Id` sessions, `ping`,
  `logging/setLevel`, `resources/subscribe`, server→client
  `elicitation/create`, GET notification stream, DELETE termination.
  Kept so older hosts keep working; `mcp.server_legacy_mode =
  auto|modern|legacy` (`auto` default: dispatch by request shape).

## Devon as an MCP server

### stdio (Claude Desktop, Cursor, Cline)

```json
{
  "mcpServers": {
    "devon": {
      "command": "python",
      "args": ["-m", "nomorals.api.mcp_server", "--stdio"]
    }
  }
}
```

Run from the repo directory (or set `cwd`). The server boots the real
context + tool registry lazily on first use, so `server/discover`
answers instantly and `tools/list` shows built-ins plus native
registry tools filtered by your grant. Memory honors `NM_HOME`/config
— the same memory Devon herself uses.

Boot depth (`mcp.server_stdio_mode`, or `--mode`):
`standard` (default: memory + full registry), `full` (+ model router),
`memory` (memory only; tool calls refuse honestly).

Principal (`mcp.server_stdio_principal`, or `--principal`):
`local` (default bounded grant), `owner` (full grant — the spawning
client is you), `token` (owner only when `NM_MCP_TOKEN` matches
`api.token`).

### Streamable HTTP

Mounted on the API server at `/mcp` (`mcp.server_enabled`, default on):
`POST` (JSON or SSE by `Accept`), `GET` (legacy notification stream;
405 without a session), `DELETE` (legacy session termination; 405
without a session), `Mcp-Session-Id` sessions in legacy mode only,
Origin validation (localhost + `mcp.server_allowed_origins`). Auth is
the API principal model — token holders act as owner, no-token local
requests get the bounded grant. Every method checks the grant: memory
reads need `mem.read`, writes `mem.write`, tools are gated per-tool.

### What it exposes

- Tools: `memory_query`, `memory_write`, `tool_call` (proxy),
  `research_run`, plus native registry tools
  (`mcp.server_tools = both|native|proxy`, `mcp.server_expose =
  granted|all`, optional `mcp.server_tool_prefix`, pagination via
  `mcp.server_page_size`, 0 = one page).
- Resources: `devon://memory/facts`, `.../facts/{id}`,
  `.../entities`, `.../timeline`, `devon://system/status`, with
  subscribe + updated notifications (legacy) and
  `subscriptions/listen` (stateless).
- Prompts: `devon-brief`, `devon-recall`. Completion, logging,
  progress, cancellation, list-changed all implemented.
- Confirm-required tools ask the human in the client via
  `elicitation/create` when the client declares it
  (`mcp.server_elicitation = confirm|off`), then mint the registry
  confirmation token — in legacy mode as a server→client request,
  in stateless mode as an `input_required` result the client retries
  with `inputResponses` + the echoed `requestState` (HMAC-signed,
  5-minute life by default, bound to the principal and the request
  digest; `mcp.server_request_state_key` or `NM_MCP_REQUEST_STATE_KEY`
  for multi-instance deploys). Biometric tools still refuse.

### Proof harness

`python scripts/mcp_proof.py` — one run, plain PASS/FAIL per check
(stdio + a real local Streamable-HTTP server, isolated NM_HOME).
It proves the server speaks 2026-07-28 correctly on this machine; it
does NOT prove an outside host connects — the try-it steps printed
at the end cover that (paste the client config, restart the host,
ask it to list Devon's tools).

## Devon as an MCP client

Opt-in, per server. In `config.toml`:

```toml
[mcp]
enabled = true

[mcp.servers.context7]
enabled = true

[mcp.servers.my-server]
command = "npx"
args = ["-y", "my-mcp-server"]
env = ["MY_API_KEY"]        # names only; values from environment
enabled = true

[mcp.servers.remote]
transport = "http"
url = "https://example.com/mcp"
enabled = true
[mcp.servers.remote.headers_env]
Authorization = "REMOTE_TOKEN"   # header value from this env var
```

Shipped defaults: context7, github, playwright, serena, graphify
(OAuth), blender, since-cutoff, bestax, upload-post, humanpages,
sato-hub, ceki. Nothing connects until master + server are enabled
(config, or runtime via `/mcp enable <server>`).

Surfaces, all on the same shared manager:

- Chat: `/mcp` status · `list` · `tools [server]` (with schemas) ·
  `call <server> <tool> [json]` · `resources/read/prompts/prompt` ·
  `enable/disable/connect/ping/close` · `server` (her own surface +
  client config snippet).
- CLI: `nm mcp …` (same verbs), `nm mcp serve`, `nm mcp server`.
- Brain tools: `mcp_call`, `mcp_list_tools` (descriptions + input
  schemas), `mcp_resources`, `mcp_prompts`, `mcp_status`,
  `mcp_manage`, `mcp_server_info`.
- Hub gateway: `/control mcp`, `nm control mcp-call` — governed,
  receipted, grant-checked.

Client behaviour: pagination followed to completion, list caching with
list-changed invalidation, progress callbacks, cancellation on timeout,
auto-reconnect (`mcp.auto_reconnect`), roots from `mcp.roots`
(default NM_HOME), sampling (`mcp.sampling = off|devon`), elicitation
(`mcp.elicitation = off|decline`), Streamable-HTTP GET stream +
session DELETE + re-initialize on expiry, OAuth authorization-code +
PKCE for hosted servers (`oauth = "auto"` per server or `mcp.oauth`;
tokens in `$NM_HOME/mcp_oauth.json`, 0600).

## No hard caps

Every limit is user-configurable with unlimited (0) as the default:
`mcp.max_servers`, `mcp.max_payload_bytes`, `mcp.chat_text_cap`,
`mcp.server_page_size`, `mcp.server_max_workers`,
`mcp.server_memory_limit_max`, `mcp.server_research_max_results`,
`mcp.server_session_ttl_s`, `mcp.server_list_ttl_ms`,
`mcp.server_mrtr_ttl_s`. Timeouts bound waiting, not work
(`mcp.default_timeout_s`, per-server `timeout_s`; per-call 0 waits
forever).

Security bounds (Dec-11 fetch reference, GHSA-hv7x-73r7-c6pf) are
the deliberate exception: `tools.fetch_max_body_bytes` (default
5 MiB + 64 KiB on the wire), `tools.fetch_max_decompressed_bytes`
(default 5 MiB after decompression), `tools.fetch_page_deadline_s`
(default 60 s for fetch + simplification) and
`tools.fetch_max_concurrent_extractions` (default 4). Each is
configurable and 0 disables it — but 0 means an arbitrary URL can
hand the fetcher an unbounded gzip bomb, so the safe defaults are
on unless the operator opts out. See `docs/MCP_STATELESS_AUDIT.md`.
