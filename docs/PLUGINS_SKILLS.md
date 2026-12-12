# Plugins & Skill Packages

Two extension systems, one surface story:

- **Plugins** (`nomorals/plugins/`) — installable units, each a directory
  with a `plugin.json` manifest plus Python modules. A plugin can
  contribute **chat commands** (`/shout`), **brain tools**, hooks and
  lifecycle entry points, under declared permissions and limits.
- **Skill packages** (`nomorals/skills/`) — versioned, executable units
  that wire existing brain tools into a named, bench-proven procedure.
  They are the runnable twin of the flat-file **skillbook** (prose the
  brain reads, `/skills show|search|drafts|promote|distill`); packages
  live under `/skills pkg …` so every filebook verb keeps its meaning.

Both are reachable from chat (owner-only), from the brain (tools), and
from the CLI (see the cmdline surface). Every surface delegates to the
same organ — chat and brain never re-implement behaviour:

| Organ | Contract | Published as |
|---|---|---|
| `nomorals.plugins.bridge.PluginBridge(context)` | `sync / status / list_plugins / activate / deactivate / dispatch_command(kind, arg, tail, message) / commands() / tools()` | `context.extras["plugin_bridge"]` |
| `nomorals.skills.service.SkillService(db, tools, actor=…, capabilities=…)` | dict-returning `list_packages / get / search / recommend / validate / scaffold / install / enable / disable / dry_run / run / pin / versions / diff / verify / export / import_package / uninstall / bench / tickets / resolve_ticket / compile / compiled_status / retire_compiled / status` | `context.extras["skill_service"]` (cached by the tool surface) |

Surfaces resolve the organ defensively: a published instance wins,
otherwise one is constructed on demand from the context and cached back
into `extras`. If the organ module is absent or refuses to construct,
`status` reports `available: False` with the reason and every other
action fails with that same reason — never a pretend success.

## Architecture

```
chat /plugin ──┐                         ┌─ plugin roots (dirs with plugin.json)
chat /<kind> ──┤  runtime_expression     ├─ marketplace (install sources)
brain plugin ──┼─► tools/plugin_control ─► plugins.bridge.PluginBridge
               │                         └─ contributed commands/tools registry
chat /skills pkg ─┐
brain skill_package ┼─► tools/skill_package ─► skills.service.SkillService
                    │                            ├─ registry (versions/pins)
                    │                            ├─ runner (dry_run/run)
                    │                            ├─ bench + repair tickets
                    │                            └─ compiler (compiled form)
chat /skills ─────┘  (filebook, unchanged)
```

Plugin-contributed commands reach chat two ways, both live:

1. **Registered kinds.** On sync the bridge may call
   `nomorals.social.chat.control.register_dynamic_command(kind,
   min_args, max_args, public=…, details=…, oneliner=…)`; the kind then
   parses like any built-in, appears in `/help` and `/list` (group
   "plugins — contributed commands"), and dispatch falls through to
   `bridge.dispatch_command`. `unregister_dynamic_command(kind)`
   removes it everywhere. Built-in kinds can never be shadowed —
   registering over one returns `False`.
2. **Bridge-claimed kinds.** If the bridge never registers, the runtime
   still consults `bridge.commands()` when `parse_control` rejects a
   `/kind`: a claimed kind dispatches to the plugin instead of falling
   into ordinary chat. It just has no help/list slot.

Either way a contributed command is **owner-only** unless the manifest
marks it `public: true` (and, for registered kinds, the bridge passes
`public=True`).

## Authoring a plugin

A plugin is a directory containing `plugin.json` and Python modules:

```
weather-pack/
  plugin.json
  weather_pack.py
```

`plugin.json`:

```json
{
  "name": "weather-pack",
  "version": "1.0.0",
  "display_name": "Weather Pack",
  "description": "Forecasts in chat and as a brain tool.",
  "author": "owner",
  "license": "MIT",
  "tags": ["weather"],
  "entry_points": {"main": "weather_pack:run"},
  "lifecycle": {"on_install": "weather_pack:setup"},
  "contributes": {
    "commands": [
      {"name": "forecast", "title": "Forecast",
       "description": "Forecast for a place",
       "entry": "weather_pack:forecast_cmd",
       "aliases": ["fc"], "usage": "/forecast <place>",
       "min_args": 1, "max_args": null, "public": true}
    ],
    "tools": [
      {"name": "forecast", "description": "Forecast for a place",
       "schema": {"type": "object",
                  "properties": {"place": {"type": "string"}},
                  "required": ["place"]},
       "entry": "weather_pack:forecast_tool",
       "capability": "net.out", "kind": "net", "confirm": false}
    ]
  },
  "permissions": ["network.fetch", "notify.send"],
  "limits": {"entry_timeout_s": 30, "fetch_calls": 20, "chat_calls": 10}
}
```

`weather_pack.py`:

```python
def setup(caps):
    """Lifecycle: on_install. `caps` is the granted-capability facade;
    anything not declared in `permissions` raises PermissionDenied."""

def forecast_cmd(caps, arg, tail, message):
    """Chat command entry: fn(caps, arg, tail, message); shorter
    signatures are accepted. Return the reply text (or a dict with
    `text`)."""
    place = tail or arg
    return f"forecast for {place}: …"

def forecast_tool(caps, place):
    """Brain tool entry; arguments follow the declared schema."""
    return {"ok": True, "place": place, "forecast": "…"}
```

Rules that bite:

- Names match `[a-z][a-z0-9_-]{0,63}` and are unique within their kind
  (command aliases included).
- A contributed command/tool **without an `entry`** is legacy-legal but
  uncallable: it is named in `manifest.warnings` and surfaced in status
  instead of silently dropped.
- Permissions are dotted strings; known set: `artifacts.read`,
  `artifacts.write`, `network.fetch`, `storage.kv`, `llm.chat`,
  `notify.send`. Unknown permissions are rejected at install — fail
  fast, no silent grants. Unknown top-level manifest keys are kept in
  `manifest.extra` (forward-compat).
- `dependencies` entries name other plugins with version specs
  (`"helper-lib>=1.2"`); `requirements` names Python packages.
- Limits: `0` means **unlimited** everywhere. Owner env overrides win
  over manifest values at runtime.

Install and drive it:

```
/plugin install /path/to/weather-pack
/plugin enable weather-pack
/forecast Lagos
/plugin commands
/plugin disable weather-pack
/plugin remove weather-pack
```

## Authoring a skill package

A package is a manifest (dict / JSON) naming the tools it wires, in
execution order, with input/output schemas:

```json
{
  "name": "summarize-url",
  "version": "1.0.0",
  "description": "Fetch a page and summarize it",
  "owner": "owner",
  "tags": ["research"],
  "tools": ["web", "summarize"],
  "input_schema": {"url": "str"},
  "output_schema": {"summary": "str"},
  "wiring": [
    {"tool": "web", "inputs": {"url": "$input.url"}},
    {"tool": "summarize", "inputs": {"text": "$prev.text"}}
  ],
  "retries": {"max": 2},
  "timeout_s": 60
}
```

- `name`: 1–64 chars, letters/digits plus `_ . -`, not reserved, no
  XML tags. `version`: semver-ish (`1.0.0`, `2.1-rc1`).
- `tools` must be a non-empty list in execution order; each step's
  output chains into the next as `input` unless `wiring` says
  otherwise. `$env.VAR` wiring reads the environment when allowed
  (see `NM_SKILL_ALLOW_ENV`).
- Start from a scaffold instead of hand-writing:
  `/skills pkg` surfaces and the brain tool's `scaffold` action return
  a starter manifest to edit, `validate`, then `install`.

Lifecycle from chat:

```
/skills pkg list
/skills pkg search summarize a web page
/skills pkg show summarize-url
/skills pkg dry summarize-url        # plan, no execution
/skills pkg run summarize-url https://example.com
/skills pkg pin summarize-url 1.0.0
/skills pkg bench summarize-url
/skills pkg tickets                  # repair queue
/skills pkg compile summarize-url
/skills pkg retire summarize-url     # drop compiled form, keep package
```

## Lifecycle

**Plugin:** discovered (roots scanned) → installed (manifest validated,
permissions granted, consent per `NM_PLUGIN_CONSENT`) → enabled
(contributed commands/tools live) ⇄ disabled → removed. `/plugin sync`
rescans roots and re-registers contributions; a plugin that fails to
load is named in `/plugin status` with its error, never silently
absent. Enable/disable is live — no restart.

**Skill package:** scaffolded → validated → installed (versioned) →
enabled ⇄ disabled → pinned (a version is held while newer ones land)
→ benched (outcomes scored over `NM_SKILL_BENCH_WINDOW`) → compiled
(a proven package gets a compiled form, `compiled.<name>`) → retired
(compiled form dropped; the interpreted package stays and can
recompile) → uninstalled. Failed runs open **repair tickets**;
`/skills pkg tickets` lists them and resolving one records the fix.
`diff`/`versions`/`verify`/`export`/`import` cover version hygiene.

## Conflicts

Two plugins claiming the same command kind or tool name, or a plugin
claiming a built-in kind:

- A **built-in kind always wins**: dynamic registration over a built-in
  is refused outright, whatever the policy below says.
- `NM_PLUGIN_CONFLICT` governs plugin-vs-plugin:
  - `refuse` (default) — the later claimant is refused and named in
    status; the rest of that plugin still lives.
  - `namespace` — the later claimant registers as `<plugin>-<kind>`.
  - `plugin_wins` — the later claimant displaces the incumbent.
  Conflicts are never silent: every one is recorded in status.
- Skill package names are unique per version in the registry; pinning
  holds a version against newer installs instead of conflicting.

## Caps & environment

All caps are user-configurable; `0` = unlimited (no hard cap the owner
cannot lift). Env keys land on `Settings.plugins` / `Settings.skills`
fields via `_ENV_MAP` (section.field mapping), and the organs also read
the environment directly — explicit env wins over manifest/package
values.

### Plugins (`Settings.plugins`)

| Env | Field | Default | Meaning |
|---|---|---|---|
| `NM_PLUGINS_LIVE` | `plugins.live` | `on` | Load/enable plugins in the running system. Off = surfaces list/inspect, nothing plugin-contributed executes. |
| `NM_PLUGIN_CONFLICT` | `plugins.conflict` | `refuse` | `refuse` \| `namespace` \| `plugin_wins` (see Conflicts). |
| `NM_PLUGIN_MAX_BYTES` | `plugins.max_bytes` | `100 MiB` | Max size of one plugin package. |
| `NM_PLUGIN_MAX_DOWNLOAD_BYTES` | `plugins.max_download_bytes` | `100 MiB` | Max size of one marketplace download. |
| `NM_PLUGIN_ENTRY_TIMEOUT_S` | `plugins.entry_timeout_s` | `60` | Bound on one plugin entry/command call; `0` disables. |
| `NM_PLUGIN_FETCH_BYTES` | `plugins.fetch_bytes` | `10 MiB` | Bytes a plugin may fetch per run. |
| `NM_PLUGIN_FETCH_CALLS` | `plugins.fetch_calls` | `100` | Fetches a plugin may make per run. |
| `NM_PLUGIN_CHAT_CALLS` | `plugins.chat_calls` | `50` | Chat sends per plugin run. |
| `NM_PLUGIN_TEST_TIMEOUT_S` | `plugins.test_timeout_s` | `120` | Bound on one plugin self-test; `0` disables. |
| `NM_PLUGIN_CONSENT` | `plugins.consent` | `manifest` | First-activation consent: `manifest` (installing is the consent) \| `prompt` (pending request; activation refuses until approved) \| `deny_new` (refusal, nothing recorded). |

### Skills (`Settings.skills`)

| Env | Field | Default | Meaning |
|---|---|---|---|
| `NM_SKILL_ALLOW_ENV` | `skills.allow_env` | `on` | `$env.VAR` wiring. Unset in env: on for owner/cli actors, off for everyone else; explicit env wins over actor. |
| `NM_SKILL_MAX_RETRIES` | `skills.max_retries` | `2` | Automatic re-runs of a failed package step. |
| `NM_SKILL_MAX_DESCRIPTION` | `skills.max_description` | `0` | Package description length cap. |
| `NM_SKILL_BENCH_WINDOW` | `skills.bench_window` | `20` | Recent outcomes the bench verdict reads. |
| `NM_SKILL_PROMOTE_AFTER` | `skills.promote_after` | `2` | Successful runs that promote a draft (mirrors the skillbook's two-mission rule). |
| `NM_SKILL_ROUTE_LIMIT` | `skills.route_limit` | `5` | Packages routing offers per task; `0` = unlimited. |

## Surfaces

### Chat (owner-only)

- `/plugin` / `/plugins` — `list | status | info <name> | enable
  <name> | disable <name> | install <path|url|name> | remove <name> |
  run <kind> [args…] | sync | commands | tools | marketplace [query] |
  review <name>`. Bare `/plugin` renders a designed card (family
  `plugin`) with enable/disable + info buttons per displayed plugin,
  Sync/Commands buttons and the house 🏠 Home button; every command in
  the text is individually copyable.
- `/<kind>` — any plugin-contributed command (see Architecture).
- `/skills pkg …` — `list | show <name> | search <task> | recommend
  <task> | run <name> [inputs…] | dry <name> | enable <name> | disable
  <name> | pin <name> [version] | bench <name> | tickets | resolve
  <ticket> [note] | compile <name> | retire <name> | status |
  versions <name> | verify <name> | validate <name> | install
  <source> | scaffold <name> [description] | uninstall <name>`.
  Bare list renders the `skills`-family card with run/info buttons per
  package. Filebook verbs are untouched.

### Brain tools

- `plugin` (`sys.config`; write actions additionally require
  `exec.install`): actions `list | status | info | enable | disable |
  install | remove | run | sync | commands | tools | marketplace |
  review`.
- `skill_package` (`sys.config`; writes require `db.write`,
  `run`/`dry_run`/`compile`/`bench` require `exec.code`): actions
  mirror `SkillService` — `list | get | search | recommend | validate |
  scaffold | install | enable | disable | dry_run | run | pin |
  versions | diff | verify | export | import | uninstall | bench |
  tickets | resolve_ticket | compile | compiled_status |
  retire_compiled | status`.

Both return dicts with a designed `text` rendering and individually
copyable `commands`. `/plugin`, `/plugins` and `/skills` are
brain-admin kinds: they run with no model up, because a broken plugin
or skill must never lock the owner out of disabling it.

### Output families

System outputs wear the `plugin` (🧩 PLUGINS) and `skills`
(🧠 SKILLS) families from `social/chat/output_style.py`.

## Honest gaps

- The bridge/service organs land in parallel with these surfaces; until
  a given organ is present and proven on the owner's box, its surface
  reports `available: False` rather than claiming behaviour. Live
  proof (install → enable → contributed command in a real chat;
  package run/bench/compile) is still owed on the Windows box.
- A bridge-claimed (unregistered) plugin command has no `/help` page
  or `/list` slot and is invisible to the public menu — registration
  via `register_dynamic_command` is what buys catalog presence.
  Modules that imported `PUBLIC_COMMANDS` by value before a dynamic
  registration will not see the update; `caller_may_run` (the gate)
  reads the live binding and does.
- Marketplace/review depth depends on the bridge's marketplace organ;
  the surface passes the query/name through and renders whatever rows
  come back.
- `/skills pkg run` from chat passes trailing words as a single
  `text` input; structured inputs are the brain tool's `args` (or a
  package whose input schema is a single text field).
- Plugin code runs in-process under declared permissions and limits;
  it is not a sandbox against a malicious plugin the owner chose to
  install and consent to. Consent + review are the gate.
