"""Brain tool ``skill_package``: executable skill packages.

The flat-file skillbook (``/skills show|search|drafts|promote|
distill``) is prose the brain reads. Skill *packages* are the
executable twin: versioned, validated, bench-proven units the system
can run, pin, compile and retire. This tool is the brain surface over
``nomorals.skills.service.SkillService`` (the service worker owns
that module; this surface codes defensively against its contract —
dict-returning methods — so either side can land first).

Construction: ``SkillService(db, tools, actor, capabilities)`` from
the registry's context, cached in ``context.extras["skill_service"]``
keyed to the db it was built against. When the service module does
not exist yet, ``status`` reports ``available: False`` honestly and
every other action fails with that reason — never a pretend run.

Capability: registers under ``sys.config``; write actions additionally
need ``db.write`` and ``run``/``dry_run``/``compile`` need
``exec.code`` on the context grant when a grant is visible. The chat
twin is ``/skills pkg …``; see docs/PLUGINS_SKILLS.md.
"""

from __future__ import annotations

import inspect
from typing import Any

__all__ = [
    "SKILL_PACKAGE_ACTIONS",
    "format_skill_reply",
    "register",
    "service_from_context",
    "service_from_registry",
    "skill_package_action",
]

#: action -> SkillService method name (the contract).
_METHODS = {
    "list": "list_packages",
    "get": "get",
    "search": "search",
    "recommend": "recommend",
    "validate": "validate",
    "scaffold": "scaffold",
    "install": "install",
    "enable": "enable",
    "disable": "disable",
    "dry_run": "dry_run",
    "run": "run",
    "pin": "pin",
    "versions": "versions",
    "diff": "diff",
    "verify": "verify",
    "export": "export",
    "import": "import_package",
    "uninstall": "uninstall",
    "bench": "bench",
    "tickets": "tickets",
    "resolve_ticket": "resolve_ticket",
    "compile": "compile",
    "compiled_status": "compiled_status",
    "retire_compiled": "retire_compiled",
    "status": "status",
}

SKILL_PACKAGE_ACTIONS = tuple(_METHODS)

_ALIASES = {
    "show": "get", "info": "get", "describe": "get",
    "ls": "list", "packages": "list",
    "dry": "dry_run", "dry-run": "dry_run",
    "remove": "uninstall", "delete": "uninstall", "rm": "uninstall",
    "import_package": "import",
    "retire": "retire_compiled",
    "compiled": "compiled_status",
    "resolve": "resolve_ticket",
}

#: Actions that mutate package state (db.write on top of sys.config).
_WRITE_ACTIONS = frozenset({
    "scaffold", "install", "enable", "disable", "pin", "import",
    "uninstall", "resolve_ticket", "retire_compiled",
})
#: Actions that execute package code / compile it (exec.code).
_EXEC_ACTIONS = frozenset({"run", "dry_run", "compile", "bench"})

_COMMANDS = [
    "/skills pkg list", "/skills pkg status",
    "/skills pkg search <task>", "/skills pkg tickets",
]


def _context_of(registry: Any) -> Any:
    return getattr(registry, "context", None)


def service_from_context(context: Any,
                         tools: Any = None) -> tuple[Any, str]:
    """(service, error) — cached SkillService for this context, else
    one constructed from (db, tools, actor, capabilities).
    ``(None, reason)`` when it cannot exist yet; never raises."""
    extras = getattr(context, "extras", None)
    db = getattr(context, "db", None)
    if isinstance(extras, dict):
        cached = extras.get("skill_service")
        if cached is not None and extras.get(
                "_skill_service_db_id") == id(db):
            return cached, ""
    try:
        from ..skills.service import SkillService
    except Exception as exc:  # noqa: BLE001 - absent organ, honest word
        return None, (f"skill package service unavailable: "
                      f"{type(exc).__name__}: {exc}")
    if tools is None:
        tools = getattr(context, "tools", None)
    actor = str(getattr(context, "actor", "") or "devon")
    capabilities = getattr(context, "capabilities", None)
    try:
        # The landed signature is (db, tools, *, actor, capabilities);
        # the contract as briefed was positional — try both shapes.
        try:
            service = SkillService(db, tools, actor=actor,
                                   capabilities=capabilities)
        except TypeError:
            service = SkillService(db, tools, actor, capabilities)
    except TypeError:
        # Contract drift guard: try the shorter constructions before
        # giving up — a service that exists must stay reachable.
        service = None
        last: Exception | None = None
        for build in (lambda: SkillService(db, tools),
                      lambda: SkillService(db),
                      lambda: SkillService()):
            try:
                service = build()
                break
            except Exception as exc:  # noqa: BLE001
                last = exc
        if service is None:
            return None, (f"skill package service would not "
                          f"construct: {type(last).__name__}: {last}")
    except Exception as exc:  # noqa: BLE001
        return None, (f"skill package service would not construct: "
                      f"{type(exc).__name__}: {exc}")
    if isinstance(extras, dict):
        try:
            extras["skill_service"] = service
            extras["_skill_service_db_id"] = id(db)
        except Exception:  # noqa: BLE001 - caching is a bonus
            pass
    return service, ""


def service_from_registry(registry: Any) -> tuple[Any, str]:
    return service_from_context(_context_of(registry), tools=registry)


def _grant_allows(context: Any, capability: str) -> bool:
    grant = getattr(context, "capabilities", None)
    if grant is None:
        return True
    grants = getattr(grant, "grants", None)
    if callable(grants):
        try:
            return bool(grants(capability))
        except Exception:  # noqa: BLE001
            return True
    try:
        return capability in grant or "*" in grant
    except Exception:  # noqa: BLE001
        return True


def _rows(data: dict[str, Any]) -> list[dict[str, Any]]:
    for key in ("packages", "items", "results", "entries", "tickets",
                "versions", "skills"):
        rows = data.get(key)
        if isinstance(rows, (list, tuple)):
            return [r if isinstance(r, dict) else {"name": str(r)}
                    for r in rows]
    return []


def format_skill_reply(data: dict[str, Any], *,
                       title: str = "skill packages") -> str:
    """Designed system-message rendering: framed, one row per
    package, every command individually copyable."""
    lines = [f"╭─ 🧠 {title} ─────────────────────────"]
    if not data.get("ok", True):
        lines.append(f"│ ✗ {data.get('error', 'unknown error')}")
    rows = _rows(data)
    if rows:
        for row in rows[:24]:
            name = str(row.get("name") or row.get("id")
                       or row.get("package") or row.get("ticket")
                       or "?")
            state = str(row.get("state") or row.get("status") or "")
            version = str(row.get("version") or row.get("pinned")
                          or "")
            mark = "●" if state in ("enabled", "active", "live",
                                    "compiled", "open") else "○"
            bits = " · ".join(b for b in (state, version) if b)
            lines.append(f"│ {mark} {name}"
                         + (f" — {bits}" if bits else ""))
            desc = str(row.get("description") or row.get("summary")
                       or row.get("title") or "")
            if desc and desc != name:
                lines.append(f"│    {desc[:110]}")
    elif data.get("ok", True):
        shown = 0
        for key, value in data.items():
            if key in ("ok", "action", "commands", "text", "items"):
                continue
            text = str(value)
            if len(text) > 150:
                text = text[:147] + "…"
            lines.append(f"│ {key}: {text}")
            shown += 1
            if shown >= 14:
                break
        if not shown:
            lines.append("│ (nothing to show yet)")
    commands = data.get("commands") or _COMMANDS
    if isinstance(commands, (list, tuple)) and commands:
        lines.append("├─ copyable commands ─────────────")
        for command in list(commands)[:10]:
            lines.append(f"│ `{command}`")
    lines.append("╰─────────────────────────────────")
    return "\n".join(lines)


def _invoke(service: Any, method: str,
            candidates: dict[str, Any]) -> Any:
    """Call ``service.<method>`` passing only the candidate kwargs
    its signature declares (aliases included); a ``**kwargs`` method
    receives the non-empty core set. Positional-only signatures get
    the name/query first."""
    fn = getattr(service, method, None)
    if not callable(fn):
        raise AttributeError(
            f"SkillService has no {method}() yet")
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return fn(**{k: v for k, v in candidates.items()
                     if v not in ("", None)})
    if any(p.kind is inspect.Parameter.VAR_KEYWORD
           for p in params.values()):
        # Declared parameters only: alias candidates (package/id/…)
        # must not leak into **overrides-style sinks (scaffold).
        declared = {k for k in params
                    if params[k].kind is not
                    inspect.Parameter.VAR_KEYWORD}
        return fn(**{k: v for k, v in candidates.items()
                     if k in declared and v not in ("", None)})
    accepted = {k: v for k, v in candidates.items() if k in params}
    required = [p for p in params.values()
                if p.default is inspect.Parameter.empty
                and p.kind in (inspect.Parameter.POSITIONAL_ONLY,
                               inspect.Parameter.POSITIONAL_OR_KEYWORD)]
    missing = [p for p in required if p.name not in accepted]
    if missing:
        # Fill required positionals from the candidate pool in a
        # sensible order (name-ish first, then query/source/text).
        pool = [candidates[k] for k in
                ("name", "package", "id", "query", "task", "source",
                 "path", "text", "ticket_id", "version")
                if candidates.get(k) not in ("", None)]
        args = []
        for param in missing:
            if pool:
                args.append(pool.pop(0))
            else:
                args.append("")
        return fn(*args, **accepted)
    return fn(**accepted)


def _query_delegate(registry, context, action, *, name, query, version,
                    text, args, ticket_id, limit, extra):
    """Parity-query delegation with legacy brain-tool shapes."""
    from types import SimpleNamespace
    from ..skills.query import skills_query
    name = name or extra.get("package") or extra.get("id") or ""
    if not isinstance(name, str):
        return {"ok": False, "action": action,
                "error": "name must be a string", "commands": _COMMANDS}
    tools = registry if hasattr(registry, "call") else \
        getattr(context, "tools", None)
    ctx = SimpleNamespace(
        db=getattr(context, "db", None), tools=tools,
        actor=str(getattr(context, "actor", "") or "devon"),
        capabilities=getattr(context, "capabilities", None),
        settings=getattr(context, "settings", None),
        extras=getattr(context, "extras", None))
    # Ensure the cached service (if any) is the one the query uses,
    # and a live service exists for context.db stores.
    if isinstance(ctx.extras, dict) and \
            ctx.extras.get("skill_service") is None and ctx.db is not None:
        service_from_context(context, tools=tools)
        ctx.extras = getattr(context, "extras", None)
    kw: dict[str, Any] = {"limit": limit or 10000}
    q_action = {"get": "show", "compiled_status": "compiled"}.get(
        action, action)
    if name:
        kw["name"] = name
    if version or extra.get("version"):
        kw["version"] = version or extra.get("version")
    if action in ("search", "recommend"):
        kw["query"] = query or extra.get("q") or text
    if action == "scaffold":
        kw["description"] = extra.get("description") or text
        if extra.get("tools") is not None:
            kw["tools"] = extra["tools"]
        if extra.get("tags") is not None:
            kw["tags"] = extra["tags"]
    if action in ("install", "validate") and isinstance(args, dict):
        kw["manifest"] = args
    if action == "import" and isinstance(args, dict):
        kw["package"] = args
    if action in ("run", "dry_run"):
        kw["inputs"] = args if isinstance(args, dict) else \
            ({"text": text} if text else {})
    if action == "resolve_ticket":
        kw["ticket_id"] = ticket_id or name
        kw["note"] = text or extra.get("note") or ""
    if action == "diff":
        kw["v1"] = extra.get("v1") or version
        kw["v2"] = extra.get("v2") or ""
    if action == "tickets" and extra.get("status"):
        kw["status_filter"] = extra["status"]
    if action == "compile":
        if extra.get("min_runs") is not None:
            kw["min_runs"] = extra["min_runs"]
        if extra.get("min_success_rate") is not None:
            kw["min_success_rate"] = extra["min_success_rate"]
    out = skills_query(q_action, context=ctx, **kw)
    data: dict[str, Any] = {"ok": bool(out.get("ok")), "action": action,
                            "commands": _COMMANDS}
    if not out.get("ok"):
        data["error"] = out.get("error", "failed")
        data["error_kind"] = out.get("error_kind")
        if out.get("errors"):
            data["errors"] = out["errors"]
    elif action == "list":
        data.update({"packages": out["items"], "skills": out["items"],
                     "items": out["items"], "count": out["total"]})
    elif action == "get":
        data.update({"skill": out.get("skill"), "name": name})
    elif action in ("search", "recommend"):
        data.update({"results": out["items"], "count": out["total"],
                     "query": kw.get("query", "")})
    elif action == "status":
        data.update(out.get("status") or {})
        data["available"] = True
    elif action == "scaffold":
        data.update(out.get("manifest") or {})
    elif action == "validate":
        data.update({"ok": bool(out.get("valid")),
                     "errors": out.get("errors") or [],
                     "warnings": out.get("warnings") or []})
    elif action in ("run", "dry_run"):
        data.update(out.get("result") or {})
        data["ok"] = bool((out.get("result") or {}).get("ok"))
    elif action == "versions":
        data.update({"name": name,
                     "versions": [i["version"] for i in out["items"]],
                     "active_version": out.get("active_version")})
    elif action == "tickets":
        data.update({"tickets": out["items"], "open": out.get("open", 0),
                     "count": out["total"]})
    elif action == "bench":
        if name:
            data.update(out.get("bench") or {})
        else:
            data.update({"skills": out["items"], "count": out["total"]})
    elif action == "compiled_status":
        data.update({"compiled": out["items"], "count": out["total"]})
    elif action == "compile":
        data.update({"ok": bool(out.get("compiled_ok")),
                     "status": out.get("compile_status"),
                     "reason": out.get("reason", ""),
                     "compiled": out.get("compiled"),
                     "report": out.get("report")})
    elif action == "verify":
        data.update({"ok": bool(out.get("verified")),
                     "problems": out["items"], "count": out["total"]})
    else:
        for key in ("skill", "package", "changes", "ticket", "removed",
                    "removed_versions", "enabled", "reply"):
            if key in out:
                data[key] = out[key]
        data.setdefault("name", name)
    data.setdefault("commands", _COMMANDS)
    data["text"] = format_skill_reply(
        data, title=f"skill packages · {action}")
    return data


def skill_package_action(registry: Any, action: str = "list",
                         name: str = "", query: str = "",
                         source: str = "", version: str = "",
                         text: str = "", args: Any = None,
                         ticket_id: str = "", limit: int = 0,
                         **extra: Any) -> dict[str, Any]:
    """Run one skill-package action; always a dict, never raises.

    Wave 244: delegates to the skills parity query (same service and
    store chat/CLI/endpoint use), preserving legacy result shapes.
    Install/import/validate from a path or JSON text keep the legacy
    service route; manifest dicts go through the query."""
    if not isinstance(action, str) or not action.strip():
        return {"ok": False, "error": "action must be a non-empty string",
                "commands": _COMMANDS}
    for _field, _val in (("name", name), ("query", query),
                         ("source", source), ("version", version),
                         ("text", text), ("ticket_id", ticket_id)):
        if _val is not None and not isinstance(_val, str):
            return {"ok": False,
                    "error": f"{_field} must be a string",
                    "commands": _COMMANDS}
    _raw_limit = limit if limit else extra.get("limit", 0)
    if isinstance(_raw_limit, bool) or not isinstance(_raw_limit, int) \
            or _raw_limit < 0:
        return {"ok": False, "error": "limit must be an integer of at "
                "least 0", "commands": _COMMANDS}
    raw = action.strip().lower().replace("-", "_")
    action = _ALIASES.get(raw, raw)
    if action not in _METHODS:
        return {"ok": False,
                "error": "unknown skill_package action; expected "
                         + " | ".join(SKILL_PACKAGE_ACTIONS),
                "commands": _COMMANDS}
    context = _context_of(registry)
    needed = None
    if action in _EXEC_ACTIONS:
        needed = "exec.code"
    elif action in _WRITE_ACTIONS:
        needed = "db.write"
    if needed and not _grant_allows(context, needed):
        return {"ok": False, "action": action,
                "error": f"skill_package {action} needs the {needed} "
                         "capability on top of sys.config — the "
                         "current grant does not carry it",
                "commands": _COMMANDS}
    _manifest_arg = args if isinstance(args, dict) else extra.get("manifest")
    _legacy_source = action in ("install", "import", "validate") and \
        not isinstance(_manifest_arg, dict)
    if not _legacy_source:
        return _query_delegate(
            registry, context, action, name=name, query=query,
            version=version, text=text, args=args, ticket_id=ticket_id,
            limit=_raw_limit, extra=extra)
    service, error = service_from_registry(registry)
    if service is None:
        if action == "status":
            data = {"ok": True, "action": action, "available": False,
                    "error": error, "packages": [],
                    "commands": _COMMANDS}
            data["text"] = format_skill_reply(
                {**data, "ok": False}, title="skill package status")
            return data
        return {"ok": False, "action": action, "available": False,
                "error": error, "commands": _COMMANDS}
    name = str(name or extra.get("package") or extra.get("id") or "")
    candidates: dict[str, Any] = {
        "name": name, "package": name, "id": name,
        "package_id": name, "skill": name,
        "query": str(query or extra.get("q") or ""),
        "task": str(query or extra.get("task") or ""),
        "source": str(source or extra.get("url") or ""),
        "path": str(source or extra.get("path") or ""),
        "version": str(version or extra.get("version") or ""),
        "text": str(text or extra.get("content") or ""),
        "content": str(text or extra.get("content") or ""),
        "description": str(extra.get("description") or text or ""),
        "args": args if args is not None else extra.get("args"),
        "inputs": args if args is not None else extra.get("inputs"),
        "ticket_id": str(ticket_id or extra.get("ticket") or name),
        "ticket": str(ticket_id or extra.get("ticket") or name),
        "resolution": str(extra.get("resolution") or text or ""),
        "note": str(text or extra.get("note") or ""),
        "manifest_dict": (args if args is not None
                          else source or text or None),
        "manifest_dict_or_path": (source or args or text or None),
        "data": (args if args is not None else source or text or None),
        "v1": str(extra.get("v1") or ""),
        "v2": str(extra.get("v2") or ""),
        "limit": _raw_limit or None,
    }
    # A limit of None must not be forced into a signature that
    # declares a real default.
    if candidates["limit"] is None:
        candidates.pop("limit")
    try:
        result = _invoke(service, _METHODS[action], candidates)
    except AttributeError as exc:
        return {"ok": False, "action": action,
                "error": f"skill package service does not offer "
                         f"{action} yet ({exc})",
                "commands": _COMMANDS}
    except Exception as exc:  # noqa: BLE001 - tool never raises
        return {"ok": False, "action": action,
                "error": f"skill_package {action} failed: "
                         f"{type(exc).__name__}: {exc}",
                "commands": _COMMANDS}
    if isinstance(result, dict):
        data = dict(result)
        data.setdefault("ok", True)
    elif isinstance(result, (list, tuple)):
        data = {"ok": True, "items": list(result)}
    elif result is None:
        data = {"ok": True}
    elif isinstance(result, bool):
        data = {"ok": result}
    else:
        data = {"ok": True, "result": result}
    data.setdefault("action", action)
    if action == "status":
        data.setdefault("available", True)
    data.setdefault("commands", _COMMANDS)
    if "text" not in data:
        data["text"] = format_skill_reply(
            data, title=f"skill packages · {action}")
    return data


def register(registry: Any) -> None:
    """Register the ``skill_package`` brain tool on the spine."""
    from ..core.policy import Capability

    @registry.register(
        "skill_package",
        description=(
            "Executable skill packages (the runnable twin of the "
            "flat-file skillbook): list/get/search/recommend inspect "
            "packages; validate/scaffold/install/enable/disable/pin/"
            "versions/diff/verify/export/import/uninstall manage "
            "their lifecycle; dry_run plans a run without executing, "
            "run executes one; bench measures a package against its "
            "cases; tickets/resolve_ticket work the repair queue; "
            "compile/compiled_status/retire_compiled manage the "
            "compiled form; status reports the whole organ. Write "
            "actions need db.write, run/dry_run/compile/bench need "
            "exec.code, on top of sys.config."),
        capability=Capability.SYS_CONFIG,
        parameters={
            "action": "str — list | get | search | recommend | "
                      "validate | scaffold | install | enable | "
                      "disable | dry_run | run | pin | versions | "
                      "diff | verify | export | import | uninstall | "
                      "bench | tickets | resolve_ticket | compile | "
                      "compiled_status | retire_compiled | status",
            "name": "str — package name/id (most actions)",
            "query": "str (search/recommend) — task words",
            "source": "str (install/import/validate) — path or url",
            "version": "str (pin/diff/verify) — version label",
            "text": "str (scaffold/resolve_ticket) — description or "
                    "resolution text",
            "args": "object (run/dry_run) — package inputs",
            "ticket_id": "str (resolve_ticket) — ticket id",
            "limit": "int (optional) — rows to return",
        },
        result_protocol="dict_ok",
    )
    def _skill_package(action: str = "list", name: str = "",
                       query: str = "", source: str = "",
                       version: str = "", text: str = "",
                       args: Any = None, ticket_id: str = "",
                       limit: int = 0) -> dict[str, Any]:
        return skill_package_action(
            registry, action, name=name, query=query, source=source,
            version=version, text=text, args=args,
            ticket_id=ticket_id, limit=limit)
