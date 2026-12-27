"""Agent-tool bridge.

Thin delegation layer: the canonical tool wrappers live with their agent
modules under ``nomorals/agents/`` (one home per concept). This module
re-exports them into the tool registry so ``ToolRegistry.register_builtins()``
wires the full agent surface — goal, project, skill, kg, improve,
model_route, failure_analyze, simulate, tool_create, reflection, autonomy, …
— without duplicating (or drifting from) their implementations.
"""

from __future__ import annotations

import importlib
import logging
from types import SimpleNamespace
from typing import Any

from ..core.errors import CapabilityDenied, ToolNotFound
from ..core.policy import Capability, CapabilitySet
from ..core.result import Err
from .registry import _format_params

__all__ = ["register", "AGENT_TOOL_MODULES", "agent_for",
           "CODING_TOOLS", "CODING_CAPABILITIES", "CodingRoleAgent",
           "RoleScopedRegistry", "failed_agent_modules"]

_log = logging.getLogger(__name__)

# Modules under ``nomorals.agents`` that expose ``register(registry)``.
# Dotted names stay under nomorals.agents too ("search.engine" →
# ``nomorals.agents.search.engine``); a module living elsewhere in the
# package (like "memory.persona") is found via the nomorals.* fallback in
# register() below.
AGENT_TOOL_MODULES = (
    "apkforge",
    "arena_researcher",
    "benchmark",
    "betdesk",
    "bisect",
    "build_swarm",
    "cipher",
    "cognition",
    "dayrecord",
    "decoder",
    "evolution",
    "exporter",
    "failure",
    "general",
    "goals",
    "idea_development",
    "improvement",
    "integrations.naija_deals",
    "investigate",
    "kg",
    "marketdesk",
    "mission",
    "monitor",
    "morning_briefing",
    "morning_pulse",
    "motivation",
    "news",
    "os.verifiers",
    "osint_graph",
    "opportunities",
    "opportunity_hunt",
    "outcome_steward",
    "planner",
    "projects",
    "pumpdesk",
    "reasoning",
    "reflection",
    "research.pipeline",
    "research_digest",
    "research_lexicon",
    "research_loop",
    "research_swarm",
    "reverse",
    "router_select",
    "search.engine",
    "shorts_publisher",
    "simulation",
    "skill_canary",
    "skill_evolution",
    "skill_synthesis",
    "skills",
    "structuring",
    "subagents",
    "toolmaker",
    "upgrade_queue",
    "watchers",
    "memory.persona",
)


#: Agent modules that failed to register, {module, error} — surfaced
#: like ToolRegistry.failed_modules() (a broken agent module must
#: never vanish invisibly; it used to be a debug-only log line).
_FAILED_AGENT_MODULES: list[dict[str, str]] = []


def failed_agent_modules() -> list[dict[str, str]]:
    """Agent tool modules that failed to register (module + error)."""
    return list(_FAILED_AGENT_MODULES)


def _module_about(dotted: str) -> str:
    """First line of a module's docstring, "" when unavailable."""
    import sys

    module = sys.modules.get(dotted)
    if module is None:
        try:
            module = importlib.import_module(dotted)
        except Exception:  # noqa: BLE001 - about is best-effort
            return ""
    doc = (getattr(module, "__doc__", "") or "").strip()
    return doc.split("\n")[0].strip() if doc else ""


def _build_agent_roster(registry: Any, query: str = "") -> dict[str, Any]:
    """Which agent does what: roles + agent modules + live tools.

    Built from the live registry at call time (never a stale snapshot):
    roles come from ``agents.role_specs.BUILTIN_ROLES``, the coding
    pipeline roster from ``agents.subagents.ROSTER``, and modules from
    ``AGENT_TOOL_MODULES`` grouped with the tools each actually
    registered (``spec.fn.__module__``). A module that registered no
    tools is listed honestly as code-only, and modules that failed to
    register are listed under ``failed_modules`` instead of vanishing.
    ``query`` filters every section by keyword (e.g. "music", "research").
    """
    needle = (query or "").strip().lower()

    def _hit(*texts: str) -> bool:
        if not needle:
            return True
        blob = " ".join(t.lower() for t in texts if t)
        return needle in blob

    # -- roles: the locked RoleSpec contracts ---------------------------
    roles: list[dict[str, Any]] = []
    try:
        from ..agents.role_specs import BUILTIN_ROLES
    except Exception:  # noqa: BLE001 - roles are best-effort here
        BUILTIN_ROLES = {}
    for name in sorted(BUILTIN_ROLES):
        spec = BUILTIN_ROLES[name]
        try:
            row = spec.to_dict()
        except Exception:  # noqa: BLE001 - one bad spec ≠ no roster
            continue
        budget = row.get("budget") or {}
        row["budget"] = {
            "wall_seconds": budget.get("wall_seconds"),
            "tokens": budget.get("tokens"),
            "children": budget.get("children"),
            "cost_usd": budget.get("cost_usd"),
        }
        if _hit(name, row.get("description") or "",
                " ".join(row.get("tools") or [])):
            roles.append(row)

    # -- coding-pipeline roster: the L5 orchestration workers ----------
    coding: list[dict[str, Any]] = []
    try:
        from ..agents import subagents as _subagents

        roster = getattr(_subagents, "ROSTER", {}) or {}
        for name in sorted(roster):
            cls = roster[name]
            about = (getattr(cls, "__doc__", "") or "").strip()
            about = about.split("\n")[0].strip() if about else ""
            if _hit(name, about, "coding subagent"):
                coding.append({"role": name, "about": about})
    except Exception:  # noqa: BLE001 - coding roster is best-effort
        pass

    # -- modules: live tools grouped by implementing module ------------
    by_module: dict[str, list[dict[str, str]]] = {}
    try:
        names = registry.names() if hasattr(registry, "names") else []
    except Exception:  # noqa: BLE001 - no names, no module rows
        names = []
    for tool_name in names:
        try:
            spec = registry.get(tool_name)
            fn = getattr(spec, "fn", None)
            dotted = getattr(fn, "__module__", "") or ""
        except Exception:  # noqa: BLE001 - one bad spec ≠ no roster
            continue
        for entry in AGENT_TOOL_MODULES:
            if dotted in (f"nomorals.agents.{entry}",
                          f"nomorals.{entry}"):
                by_module.setdefault(entry, []).append({
                    "name": tool_name,
                    "description": (getattr(spec, "description", "")
                                    or "").split("\n")[0][:200],
                })
                break
    modules: list[dict[str, Any]] = []
    for entry in AGENT_TOOL_MODULES:
        dotted = f"nomorals.agents.{entry}"
        tools = sorted(by_module.get(entry, []),
                       key=lambda t: t["name"])
        about = _module_about(dotted) or _module_about(f"nomorals.{entry}")
        if needle and not _hit(
                entry, about,
                *[f"{t['name']} {t['description']}" for t in tools]):
            continue
        if needle:
            tools = [t for t in tools
                     if _hit(t["name"], t["description"])]
        modules.append({
            "module": f"agents.{entry}",
            "about": about,
            "tools": tools,
            "tool_count": len(tools),
            "code_only": not tools,
        })

    failed = [dict(e) for e in failed_agent_modules()]
    if needle:
        failed = [e for e in failed if _hit(e.get("module", ""),
                                            e.get("error", ""))]
    total_tools = sum(m["tool_count"] for m in modules)
    return {
        "ok": True,
        "query": query or "",
        "roles": roles,
        "coding_roster": coding,
        "modules": modules,
        "failed_modules": failed,
        "totals": {
            "roles": len(roles),
            "coding_roster": len(coding),
            "modules": len(modules),
            "tools": total_tools,
            "failed_modules": len(failed),
        },
    }


class _AgentsBridgeRegistry:
    """Registry view the agent modules register through.

    Duplicate registration is first-wins, so an agent module that
    registers a name a thin ``tools/`` wrapper already claimed
    would silently lose. The bridge's contract is the opposite:
    agent modules own the real implementations. This proxy injects
    an explicit ``override_reason`` — only when the name is already
    registered and the caller gave no reason of its own — so the
    replacement happens deliberately and is ledgered as an override
    incident, never a silent overwrite. Fresh names register
    untouched. Everything else delegates to the real registry.
    """

    def __init__(self, inner: Any) -> None:
        object.__setattr__(self, "_inner", inner)

    def __getattr__(self, item: str) -> Any:
        return getattr(object.__getattribute__(self, "_inner"), item)

    def __setattr__(self, item: str, value: Any) -> None:
        setattr(object.__getattribute__(self, "_inner"), item, value)

    def register(self, name: str, fn: Any = None, **kwargs: Any) -> Any:
        inner = object.__getattribute__(self, "_inner")
        tools = getattr(inner, "_tools", None)
        if (isinstance(tools, dict) and name in tools
                and not str(kwargs.get("override_reason") or "").strip()):
            kwargs["override_reason"] = (
                "agents bridge: agent module owns the real "
                "implementation; replaces same-name tools/ wrapper")
        return inner.register(name, fn, **kwargs)


def register(registry: Any) -> None:
    """Attach the agent-module tools to a registry.

    Each agent module owns its tool's real API; we import and call its
    ``register`` hook. A module that fails to import or register (optional
    dependency, unsupported context) is skipped — the registry stays
    usable — but the failure is logged at WARNING and recorded in
    :func:`failed_agent_modules` and on the registry's own
    ``_failed_modules`` (the register_builtins surface), never
    debug-only.
    """
    for name in AGENT_TOOL_MODULES:
        try:
            # most modules live under nomorals.agents (dotted names like
            # "search.engine" too); a few live elsewhere in the package
            # (e.g. "memory.persona" → nomorals.memory.persona)
            try:
                module = importlib.import_module(f"nomorals.agents.{name}")
            except ModuleNotFoundError:
                module = importlib.import_module(f"nomorals.{name}")
            hook = getattr(module, "register", None)
            if hook is None:
                continue
            hook(_AgentsBridgeRegistry(registry))
        except Exception as exc:  # noqa: BLE001 — one bad module ≠ bad registry
            _log.warning("agent tool module %r failed to register: %s: %s",
                         name, type(exc).__name__, exc)
            entry = {"module": f"agents.{name}",
                     "error": f"{type(exc).__name__}: {exc}"}
            _FAILED_AGENT_MODULES.append(entry)
            record = getattr(registry, "record_failed_module", None)
            if callable(record):
                record(entry["module"], entry["error"])
            else:  # a duck-typed registry with only the legacy list
                failed = getattr(registry, "_failed_modules", None)
                if isinstance(failed, list):
                    failed.append(entry)

    # The "which agent does what" map (census §7): roles + modules +
    # live tools in one answerable surface, read from the live registry
    # at call time so it can never go stale.
    @registry.register(
        "agent_roster",
        description=(
            "Which agent does what: every specialist role (with its "
            "description, tool allowlist and budget), the coding-pipeline "
            "roster, and every agent module with the brain tools it "
            "actually registered. query filters by keyword (e.g. "
            "'research', 'music'). Ask this before guessing which agent "
            "handles a job."),
        capability="agent.subagents",
        parameters={
            "query": "str (optional) — keyword filter, e.g. 'research'",
        },
    )
    def agent_roster(query: str = "") -> dict[str, Any]:
        return _build_agent_roster(registry, query)


# ── Phase C: coding role handler with locked allowlist ─────────────────────
# The orchestrator offers "coding" as a plan role and delegates through
# ``context.tools.agent_for(role)``.  Before Phase C nothing answered, so
# coding-role tasks fell through to "no handler".  The handler below binds
# the role to a deny-by-default tool surface: exactly the tools a coding
# loop needs, enforced through the registry's capability system.

#: Exact tool surface for the ``coding`` role.  Nothing else — no browser,
#: no finance, no messaging, no network tools.
#:
#: Pass #70: this list and the ``coder`` RoleSpec allowlist
#: (agents/role_specs.py) are ONE surface — the mission bridge scopes
#: the loop by the spec, this bridge by this tuple, and the same run
#: must meet the same surface either way.  They had drifted (each
#: carried read/navigation names the other lacked); the union below
#: is the harmonized set, and tests/test_pass70_harmonize.py pins the
#: two lists equal plus every governed loop tool inside them, so
#: they cannot silently diverge again.  The loop's governed surface
#: (agents/coding.py: explore fs_read, edit_file, apply_patch,
#: run_tests, lint, shell_run) is the first six entries' kin — the
#: rest is the read/navigation surface around it.
CODING_TOOLS: tuple[str, ...] = (
    "fs_read",
    "edit_file",
    "apply_patch",
    "shell_run",     # sandboxed
    "run_tests",     # Phase B pytest runner
    "lint",
    "git_status",
    "git_diff",
    "search_code",
    "index_repo",    # Phase D: warm the code index the coding loop searches
    "repo_map",      # structural repo map (tools/repo_index)
    "symbol_search", # ranked symbol search / who-imports / callers
    "graph_build",   # build the queryable code graph (tools/code_graph)
    "graph_query",   # who-calls / calls / where-defined / owner / search
    "graph_status",  # code-graph status: files/nodes/edges, parser
    "show_diff",     # the working-tree diff as one read (fs.read)
    "fs_list",       # workspace navigation (fs.read)
    "fs_glob",
    "fs_info",
    "fs_search",     # content grep over the workspace (fs.read)
    "fs_read_range", # paged read of large files (fs.read)
    "fs_hash",       # streamed file hash (fs.read)
    "get_symbol",    # one symbol's source from the code index (mem.read)
)

#: Capability grant covering exactly the allowlisted tools' capabilities:
#: fs.read (fs_read, fs_list, fs_glob, fs_info, fs_search, fs_read_range,
#: fs_hash, git_status, git_diff, show_diff, index_repo, repo_map,
#: symbol_search, graph_build),
#: fs.write (edit_file, apply_patch),
#: exec.shell (shell_run, run_tests, lint),
#: mem.read (search_code, get_symbol — read the code index; graph_query,
#: graph_status — read the code graph).
#: The name check in RoleScopedRegistry still denies every non-allowlisted
#: tool, whatever its capability.
CODING_CAPABILITIES: CapabilitySet = CapabilitySet.of(
    Capability.FS_READ,
    Capability.FS_WRITE,
    Capability.EXEC_SHELL,
    Capability.MEM_READ,
)


class RoleScopedRegistry:
    """Deny-by-default view over a ToolRegistry for one agent role.

    Name check first (anything not on the allowlist is refused, even if
    its capability would otherwise be granted), then the narrowed
    capability grant flows through the registry's own enforcement in
    :meth:`ToolRegistry.call`.  A refusal names the missing capability,
    e.g. ``role 'coding' may not call 'browser': capability
    'net.browser' is not granted to this role``.
    """

    def __init__(self, inner: Any, role: str,
                 allowlist: tuple[str, ...],
                 grant: CapabilitySet) -> None:
        self._inner = inner
        self._role = role
        self._allowlist = tuple(allowlist)
        self._grant = grant

    @property
    def context(self) -> Any:
        return getattr(self._inner, "context", None)

    def names(self) -> list[str]:
        return sorted(n for n in self._inner.names() if n in self._allowlist)

    def get(self, name: str) -> Any:
        spec = self._inner.get(name)
        return spec if spec is not None and name in self._allowlist else None

    def schemas(self) -> list[dict[str, Any]]:
        return [s for s in self._inner.schemas(capabilities=self._grant)
                if s.get("name") in self._allowlist]

    def prompt_listing(self) -> str:
        lines = []
        for schema in self.schemas():
            params = _format_params(schema)
            lines.append(f"- {schema['name']}({params}): "
                         f"{schema.get('description', '')}")
        return "\n".join(lines)

    def call(self, name: str, /, *args: Any, actor: str = "coding",
             capabilities: CapabilitySet | None = None,
             **kwargs: Any) -> Any:
        """Call an allowlisted tool; refuse anything else with a clear,
        capability-naming error."""
        spec = self._inner.get(name)
        if spec is None:
            return Err(ToolNotFound(f"unknown tool {name!r}"))
        if name not in self._allowlist:
            return Err(CapabilityDenied(
                f"role {self._role!r} may not call {name!r}: capability "
                f"{getattr(spec, 'capability', '?')!r} is not granted to "
                f"this role",
                capability=getattr(spec, "capability", ""),
                actor=actor,
            ))
        grant = (self._grant if capabilities is None
                 else self._grant.intersect(capabilities))
        return self._inner.call(name, *args, actor=actor,
                                capabilities=grant, **kwargs)

    def call_many(self, calls: list[tuple[str, dict[str, Any]]],
                  *, max_workers: int = 1, actor: str = "coding",
                  **common: Any) -> list[Any]:
        """Parallel dispatch honoring the role allowlist (Phase D).

        Pre-filters to allowlisted tools so a batch never leaks a denied
        call into the inner registry's parallel path; refusals come back
        as ``Err(CapabilityDenied)`` outcomes in position."""
        scoped: list[tuple[str, dict[str, Any]]] = []
        refused: dict[int, Any] = {}
        for i, (name, kwargs) in enumerate(calls):
            spec = self._inner.get(name)
            if spec is None:
                refused[i] = Err(ToolNotFound(f"unknown tool {name!r}"))
            elif name not in self._allowlist:
                refused[i] = Err(CapabilityDenied(
                    f"role {self._role!r} may not call {name!r}: capability "
                    f"{getattr(spec, 'capability', '?')!r} is not granted to "
                    f"this role",
                    capability=getattr(spec, "capability", ""),
                    actor=actor,
                ))
            else:
                scoped.append((name, kwargs))
        results = self._inner.call_many(
            scoped, max_workers=max_workers, actor=actor,
            capabilities=self._grant, **common)
        out: list[Any] = []
        it = iter(results)
        for i in range(len(calls)):
            out.append(refused[i] if i in refused else next(it))
        return out


class CodingRoleAgent:
    """The ``coding``-role agent: Phase B's CodingAgent bound to the
    locked tool surface.  ``run(payload)`` matches the orchestrator's
    ``agent.run(task.payload).output`` contract."""

    role = "coding"

    def __init__(self, context: Any, registry: Any) -> None:
        self.context = context
        self.tools = RoleScopedRegistry(registry, "coding",
                                        CODING_TOOLS, CODING_CAPABILITIES)

    def tool_names(self) -> list[str]:
        return self.tools.names()

    def run(self, payload: dict[str, Any] | None) -> Any:
        from ..agents.coding import CodingAgent, coding_settlement

        payload = payload or {}
        task_text = (payload.get("task") or payload.get("goal") or "").strip()
        root = payload.get("root")
        # Pass #66: the scoped registry this agent was built with
        # finally reaches the loop it delegates to — before this, the
        # loop read the context's FULL registry and the allowlist
        # governed only this class's own (nonexistent) tool calls.
        agent = (CodingAgent(self.context, root=root, tools=self.tools)
                 if root else CodingAgent(self.context, tools=self.tools))
        # Pass #70: the loop is driven exactly as the mission bridge
        # drives it (roles.MissionCodingAgent) — an orchestrator-
        # delegated step is the same kind of pre-authorized
        # autonomous work, so: plan_mode=False (a plan-approval
        # pause would strand the step with nobody able to approve
        # it; the loop's "auto" default previously let a paused run
        # return an empty error the orchestrator counted as
        # success), the step payload's accept command and max_tokens
        # cap are forwarded, and the defaults are the mission
        # bridge's documented 5 iterations x 300s (the generous end
        # of the existing callers' ranges — this bridge's old 120s
        # was an undocumented inheritance from the chat caller).
        # A payload may override max_iterations / timeout, as on
        # the mission path.
        raw_cap = payload.get("max_tokens")
        result = agent.run(
            task_text or "(no task text)",
            accept=str(payload.get("accept")
                       or payload.get("accept_command") or ""),
            max_iterations=int(payload.get("max_iterations", 5)),
            timeout=float(payload.get("timeout", 300)),
            plan_mode=False,
            max_tokens=(None if raw_cap is None else int(raw_cap)),
            # Pass #66 (W10): an orchestrator-delegated step is a
            # long-running autonomous surface, like a mission step —
            # verify in the background, cap derived from the timeout.
            background_tests=True,
        )
        # Pass #70: ONE settlement builder for both bridges — the
        # output below is agents.coding.coding_settlement, the same
        # dict the mission bridge settles with (same keys, same
        # values, error present only on failure and never empty
        # there).  This bridge previously emitted its own drifted
        # shape ("summary" for the output tail, the raw error
        # always present, no steps/usage/iterations at all).
        output = coding_settlement(result, goal=task_text)
        return SimpleNamespace(output=output, ok=result.ok)


def agent_for(registry: Any, role: str) -> Any | None:
    """Resolve an orchestrator plan role to a bound agent.

    ``coding``/``coder`` keep the CodingRoleAgent on its locked tool
    surface. Every other known RoleSpec role (researcher, critic,
    architect, tester, verifier, writer — plus the legacy aliases
    research/vision/data_collection/social) resolves to a generic
    RoleAgent bound to that spec's allowlist. Returns None only for
    a genuinely unknown role — the orchestrator then resolves the
    safe read-only ``execution`` spec itself, and a step nobody can
    handle fails honestly instead of settling as success.
    """
    key = (role or "").strip().lower()
    context = getattr(registry, "context", None)
    if key in ("coding", "coder"):
        return CodingRoleAgent(context, registry)
    from ..agents.role_specs import (
        BUILTIN_ROLES, ROLE_ALIASES, RoleAgent)

    spec = BUILTIN_ROLES.get(ROLE_ALIASES.get(key, key))
    if spec is None:
        return None
    return RoleAgent(context, spec, registry=registry)
