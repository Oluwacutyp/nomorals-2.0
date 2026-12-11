"""Devon's own body inspection: the tool-registry / policy surface.

One read-only brain tool, ``registry``, over the live ToolRegistry +
Policy: dashboard, audit, explain-why-denied, capability simulator
(dry-run), least-privilege recommendation, routine-mode status.
Devon inspects her own registry like a body — with a correct minimal
grant (db.read: inspection only; nothing here executes a tool, mints
a token, or writes). The chat twin is ``/registry`` and the CLI twin
is ``nm tools --dashboard/--explain/--audit``; all three render the
same underlying dicts through :func:`format_registry_reply`.
"""

from __future__ import annotations

from typing import Any


def format_registry_reply(data: dict[str, Any], *, title: str = "registry") -> str:
    """Designed system-message rendering: framed, tabular, every
    command individually copyable (its own backticked line)."""
    lines = [f"╭─ ⚙️ {title} ─────────────────────────"]
    if not data.get("ok", True):
        lines.append(f"│ ✗ {data.get('error', 'unknown error')}")
    elif "would_allow" in data:
        mark = "✅" if data["would_allow"] else "⛔"
        lines.append(f"│ {mark} {data.get('verdict', '')}: "
                     f"{data.get('tool', '')} "
                     f"[{data.get('capability', '')}]")
        lines.append(f"│ reason: {data.get('reason', '')}")
        for gate in data.get("gates", []):
            gmark = "✓" if gate.get("pass") else "✗"
            lines.append(f"│  {gmark} {gate.get('gate', '')}: "
                         f"{gate.get('detail', '')}")
        lp = data.get("least_privilege") or {}
        if lp.get("recommendation"):
            lines.append(f"│ least privilege: {lp['recommendation']}")
        if data.get("excess_privilege"):
            lines.append(f"│ excess privilege: "
                         f"{', '.join(data['excess_privilege'])}")
    elif "modes" in data:
        modes = data["modes"]
        lines.append(f"│ tools: {data.get('tools', 0)} · "
                     f"calls: {(data.get('stats') or {}).get('calls', 0)} · "
                     f"denied: {(data.get('stats') or {}).get('denied', 0)}")
        for key, value in modes.items():
            lines.append(f"│ {key}: {value}")
        lines.append(f"│ confirmable tools: "
                     f"{len(data.get('confirmable_tools', []))} · "
                     f"routine ticks: {len(data.get('routine_ticks', []))}")
        denied = data.get("denied_by_tool") or {}
        if denied:
            lines.append("│ denied by tool:")
            for tool, count in list(denied.items())[:10]:
                lines.append(f"│  ⛔ {tool} ×{count}")
        for row in (data.get("top_used") or [])[:8]:
            lines.append(f"│  ▸ {row.get('tool', '')}: "
                         f"{row.get('calls', 0)} calls, "
                         f"{row.get('denied', 0)} denied, "
                         f"{row.get('errors', 0)} errors")
    elif "minimal_grant" in data:
        lines.append(f"│ {data.get('tool', '')} "
                     f"[{data.get('capability', '')}]")
        lines.append(f"│ minimal grant: "
                     f"{', '.join(data['minimal_grant']) or '(none)'}")
        lines.append(f"│ {data.get('recommendation', '')}")
    else:
        for key, value in data.items():
            if key in ("ok", "commands"):
                continue
            text = str(value)
            if len(text) > 160:
                text = text[:157] + "…"
            lines.append(f"│ {key}: {text}")
    commands = data.get("commands") or [
        "/registry", "/registry audit", "nm tools --dashboard"]
    lines.append("├─ copyable commands ─────────────")
    for command in commands:
        lines.append(f"│ `{command}`")
    lines.append("╰─────────────────────────────────")
    return "\n".join(lines)


def register(registry: Any) -> None:
    """Register the ``registry`` inspection tool on the spine."""
    from ..core.policy import Capability, CapabilitySet

    @registry.register(
        "registry",
        description=(
            "Inspect Devon's own tool registry + capability policy "
            "like a body. action=dashboard (modes, usage, denials, "
            "health, confirmable + routine tools), action=audit "
            "(recent denials + denied-by-tool), action=explain "
            "(why a call would be allowed/denied, gate by gate), "
            "action=simulate (same dry-run; routine=true simulates a "
            "scheduler/system-actor firing), action=least_privilege "
            "(the minimal grant for a tool), action=describe (one "
            "tool's full spec), action=routine (routine-confirm "
            "modes + allowlist + ticks). Read-only: simulates, never "
            "executes, never consumes a confirmation token."),
        capability=Capability.DB_READ,
        parameters={
            "action": "str — dashboard | audit | explain | simulate | "
                      "least_privilege | describe | routine",
            "tool": "str (explain/simulate/least_privilege/describe) "
                    "— the tool name",
            "capabilities": "list[str] (explain/simulate) — the grant "
                            "to simulate with; default = the tool's "
                            "minimal grant",
            "routine": "bool (simulate) — simulate a routine "
                       "scheduler firing of the tool",
            "routine_mode": "str (simulate) — scoped | allowlist | "
                            "token | confirm | unlimited",
            "limit": "int (optional) — rows to return",
        },
        result_protocol="dict_ok",
    )
    def _registry(action: str = "dashboard", tool: str = "",
                  capabilities: Any = None, routine: bool = False,
                  routine_mode: str = "",
                  limit: int = 20) -> dict[str, Any]:
        action = str(action or "dashboard").strip().lower()
        try:
            if action in ("dashboard", "audit"):
                data = registry.audit_dashboard(limit=int(limit or 20))
                data["text"] = format_registry_reply(
                    data, title=f"registry {action}")
                return data
            if action == "routine":
                dash = registry.audit_dashboard(limit=1)
                data = {"ok": True, "modes": dash["modes"],
                        "routine_ticks": dash["routine_ticks"],
                        "confirmable_tools": dash["confirmable_tools"],
                        "tools": dash["tools"], "stats": dash["stats"],
                        "commands": ["/registry routine",
                                     "/registry simulate "
                                     "__snapshot_prune_tick__ routine",
                                     "nm tools --dashboard"]}
                data["text"] = format_registry_reply(
                    data, title="registry routine")
                return data
            if action in ("explain", "simulate"):
                if not tool:
                    return {"ok": False,
                            "error": f"{action} needs a tool name"}
                if capabilities:
                    grant = CapabilitySet.of(
                        *[str(c) for c in capabilities])
                else:
                    lp = registry.least_privilege(tool)
                    grant = CapabilitySet.of(
                        *(lp.get("minimal_grant") or []))
                data = registry.explain_call(
                    tool, actor=("scheduler:simulate" if routine
                                 else "devon"),
                    capabilities=grant,
                    routine_job=("simulate" if routine else ""),
                    routine_mode=routine_mode or None)
                data["text"] = format_registry_reply(
                    data, title=f"registry {action}")
                return data
            if action == "least_privilege":
                if not tool:
                    return {"ok": False,
                            "error": "least_privilege needs a tool name"}
                data = registry.least_privilege(tool)
                data["text"] = format_registry_reply(
                    data, title="registry least-privilege")
                return data
            if action == "describe":
                if not tool:
                    return {"ok": False,
                            "error": "describe needs a tool name"}
                described = registry.describe(tool)
                if described is None:
                    return {"ok": False,
                            "error": f"unknown tool {tool!r}"}
                return {"ok": True, **described}
            return {"ok": False,
                    "error": f"unknown registry action {action!r}; "
                             "expected dashboard | audit | explain | "
                             "simulate | least_privilege | describe | "
                             "routine"}
        except Exception as exc:  # noqa: BLE001 - inspection never raises
            return {"ok": False, "error": f"registry {action} failed: {exc}"}
