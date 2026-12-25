"""The ``installed_apps`` tool: what is installed on the machine
Devon runs on, and the access to it.

A thin face on :mod:`nomorals.system_profile.apps` — the inventory
is the organ's; this tool only routes arguments and shapes the
reply, exactly like ``power`` and ``smarthome`` do for their organs.

Actions: list | search | launch | running | focus | kill | refresh |
status. ``list``/``search`` read the cached inventory (and say how
stale it is); ``refresh`` re-scans now; ``launch``/``focus``/``kill``
act through the computer organ on a real desktop session.

Naming: ``apps`` is taken — ``nm apps`` and ``/apps`` are the
app-builder surface (scaffold + serve runnable apps), and
``installed_apps`` is the inventory of what the host already has.
"""

from __future__ import annotations

from typing import Any

from ..core.policy import Capability
from ..system_profile.apps import AppAccess, default_inventory

__all__ = ["register", "installed_apps", "installed_apps_sync",
           "installed_apps_query", "format_installed_apps_query",
           "INSTALLED_APPS_QUERY_ACTIONS"]

_ACTIONS = ("list", "search", "launch", "running", "focus", "kill",
            "refresh", "status")


def _access() -> AppAccess:
    return AppAccess(inventory=default_inventory())


def _rows(apps: list[Any]) -> list[dict[str, Any]]:
    return [app.to_dict() for app in apps]


def installed_apps(action: str = "list", **kwargs: Any) -> dict[str, Any]:
    """The installed-apps family, as a plain function (sync)."""
    verb = (action or "list").strip().lower()
    if verb not in _ACTIONS:
        raise ValueError(f"unknown installed_apps action {verb!r}; "
                         f"use one of {', '.join(_ACTIONS)}")
    inventory = default_inventory()
    access = _access()
    if verb == "list":
        rows, info = inventory.list_apps(
            query=str(kwargs.get("query") or ""),
            source=str(kwargs.get("source") or ""),
            limit=int(kwargs.get("limit") or 0),
            include_hidden=bool(kwargs.get("include_hidden", False)),
            force=bool(kwargs.get("force", False)))
        return {"ok": True, "apps": _rows(rows), "count": len(rows),
                "cache": info}
    if verb == "search":
        query = str(kwargs.get("query") or kwargs.get("name") or "")
        if not query.strip():
            raise ValueError("search needs a query")
        rows, info = inventory.search(
            query, source=str(kwargs.get("source") or ""),
            limit=int(kwargs.get("limit") or 0),
            include_hidden=bool(kwargs.get("include_hidden", False)))
        return {"ok": True, "query": query, "apps": _rows(rows),
                "count": len(rows), "cache": info}
    if verb == "refresh":
        result = inventory.refresh()
        return {"ok": True, "count": len(result.apps),
                "scanned_at": result.scanned_at,
                "platform": result.platform,
                "sources": result.sources, "errors": result.errors}
    if verb == "status":
        return {"ok": True, "cache": inventory.cache_info(),
                "platform": inventory.platform,
                "ttl_seconds": inventory.ttl_seconds}
    if verb == "launch":
        name = str(kwargs.get("name") or "")
        if not name.strip():
            raise ValueError("launch needs a name")
        extra = kwargs.get("args") or kwargs.get("extra_args") or []
        if isinstance(extra, str):
            extra = [extra] if extra.strip() else []
        return access.launch(name, extra_args=list(extra),
                             session=str(kwargs.get("session") or ""))
    if verb == "running":
        return access.running(str(kwargs.get("name") or ""))
    if verb == "focus":
        target = str(kwargs.get("target") or kwargs.get("name") or "")
        if not target.strip():
            raise ValueError("focus needs a target (name, pid, window)")
        return access.focus(target,
                            session=str(kwargs.get("session") or ""))
    # kill
    target = str(kwargs.get("target") or kwargs.get("name") or "")
    if not target.strip():
        raise ValueError("kill needs a target (name, pid, window)")
    return access.kill(target, session=str(kwargs.get("session") or ""))


def installed_apps_sync(action: str = "list", **kwargs: Any) -> dict[str, Any]:
    """Sync entry — the registry, the chat handler and the CLI call this."""
    try:
        return installed_apps(action, **kwargs)
    except Exception as exc:  # noqa: BLE001 - chat replies, never traces
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def register(registry: Any) -> None:
    """Attach the installed-apps family to a registry."""
    @registry.register(
        "installed_apps",
        description=(
            "Installed apps on the machine Devon runs on: what is "
            "installed, and the access to it. Actions: list=<the "
            "cached inventory, params query/source/limit/include_"
            "hidden/force; limit 0 means all; every listing says "
            "when it was scanned and whether it is stale>; search=<"
            "substring over name/publisher/executable, params query>; "
            "launch=<launch an installed app by name through the "
            "computer organ (opens a desktop session when none is "
            "open), params name/args/session>; running=<running "
            "instances of an app (windows + /proc on Linux), params "
            "name (empty = every inventoried app)>; focus=<focus a "
            "running app's window, params target (name, pid or "
            "window id)>; kill=<end a running app by name, pid or "
            "window id>; refresh=<re-scan the machine now>; status=<"
            "cache provenance + TTL>. Windows reads the Uninstall "
            "registry + Start Menu + winget; Linux reads .desktop "
            "files + PATH; macOS reads /Applications bundles."
        ),
        capability=Capability.EXEC_SHELL,
    )
    def installed_apps_tool(action: str = "list", name: str = "",
                            query: str = "", target: str = "",
                            source: str = "", session: str = "",
                            limit: int = 0, args: Any = None,
                            include_hidden: bool = False,
                            force: bool = False) -> dict[str, Any]:
        return installed_apps_sync(
            action, name=name, query=query, target=target,
            source=source, session=session, limit=limit, args=args,
            include_hidden=include_hidden, force=force)


# --- Wave 143: composed parity query ---
INSTALLED_APPS_QUERY_ACTIONS = (
    "status", "home", "actions", "list", "search", "running",
    "refresh", "launch", "focus", "kill")
_IAQ_WRITES = ("refresh", "launch", "focus", "kill")
_IAQ_SOURCE = ("installed-apps organ exactly (nomorals.tools."
               "installed_apps over system_profile.apps inventory + "
               "computer organ); host inventory as scanned, cache "
               "staleness named, missing apps never faked")
_IAQ_CATALOGUE = (
    {"name": "list", "action": "list",
     "does": "cached host inventory, paged, staleness named"},
    {"name": "search", "action": "search",
     "does": "substring over name/publisher/executable, paged"},
    {"name": "running", "action": "running",
     "does": "running instances (windows + processes)"},
    {"name": "status", "action": "status",
     "does": "cache provenance, platform and TTL"},
    {"name": "refresh", "action": "refresh",
     "does": "re-scan the host now (POST)"},
    {"name": "launch", "action": "launch",
     "does": "launch an installed app by name (POST)"},
    {"name": "focus", "action": "focus",
     "does": "focus a running app window (POST)"},
    {"name": "kill", "action": "kill",
     "does": "end a running app (POST)"},
)


def _iaq_err(msg, kind="bad_input", action="", **extra):
    return {"ok": False, "action": action, "error": msg,
            "error_kind": kind, "source": _IAQ_SOURCE, **extra}


def _iaq_page(rows, limit, offset):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def installed_apps_query(action="status", *, limit=20, offset=0,
                         query="", name="", target="", source="",
                         session="", args=None, include_hidden=False,
                         force=False, organ=None):
    """Composed surface over the installed-apps organ exactly;
    validation before any inventory/desktop touch, no second
    inventory. Writes (refresh/launch/focus/kill) act on the real
    host, so the endpoint keeps them POST-only."""
    action = str(action or "status").strip().lower()
    if action not in INSTALLED_APPS_QUERY_ACTIONS:
        return _iaq_err(
            f"unknown installed-apps action {action!r} — one of "
            f"{', '.join(INSTALLED_APPS_QUERY_ACTIONS)}", action=action)
    for n, v in (("limit", limit), ("offset", offset)):
        if isinstance(v, bool) or not isinstance(v, int):
            return _iaq_err(f"{n} must be an integer", action=action)
    if limit < 1 or offset < 0:
        return _iaq_err("limit must be >= 1 and offset >= 0",
                        action=action)
    for n, v in (("query", query), ("name", name),
                 ("target", target), ("source", source),
                 ("session", session)):
        if not isinstance(v, str):
            return _iaq_err(f"{n} must be a string", action=action)
    for n, v in (("include_hidden", include_hidden),
                 ("force", force)):
        if not isinstance(v, bool):
            return _iaq_err(f"{n} must be a boolean", action=action)
    if args is not None and not isinstance(args, str) and not (
            isinstance(args, (list, tuple))
            and all(isinstance(a, str) for a in args)):
        return _iaq_err("args must be a string or list of strings",
                        action=action)
    if action == "search" and not (query or name).strip():
        return _iaq_err("search needs a query", action=action)
    if action == "launch" and not name.strip():
        return _iaq_err("launch needs a name", action=action)
    if action in ("focus", "kill") and not (target or name).strip():
        return _iaq_err(f"{action} needs a target (name, pid, window)",
                        action=action)
    if organ is not None and not callable(organ):
        return _iaq_err("organ must be callable", action=action)

    run = organ or installed_apps
    base = {"ok": True, "action": action,
            "actions": list(INSTALLED_APPS_QUERY_ACTIONS),
            "source": _IAQ_SOURCE,
            "write": action in _IAQ_WRITES}
    try:
        if action in ("home", "actions"):
            page, meta = _iaq_page(
                [dict(s) for s in _IAQ_CATALOGUE], limit, offset)
            return {**base, "catalogue": page, **meta,
                    "note": "list/search read the cached inventory "
                            "and name its staleness; refresh "
                            "re-scans the host"}
        if action in ("list", "search"):
            out = run(action, query=query or name, source=source,
                      limit=0, include_hidden=include_hidden,
                      force=force)
            if not out.get("ok"):
                return _iaq_classify(out, action)
            rows = list(out.get("apps") or [])
            page, meta = _iaq_page(rows, limit, offset)
            return {**base, "apps": page, "cache": out.get("cache"),
                    **meta}
        if action == "running":
            out = run("running", name=name)
            if not out.get("ok"):
                return _iaq_classify(out, action)
            rows = list(out.get("instances")
                        or out.get("running") or [])
            page, meta = _iaq_page(rows, limit, offset)
            return {**base, "instances": page,
                    **{k: v for k, v in out.items()
                       if k not in ("ok", "instances", "running")},
                    **meta}
        if action == "status":
            out = run("status")
            if not out.get("ok"):
                return _iaq_classify(out, action)
            return {**base, "status": {
                k: out.get(k) for k in
                ("cache", "platform", "ttl_seconds")}}
        if action == "refresh":
            out = run("refresh")
            if not out.get("ok"):
                return _iaq_classify(out, action)
            return {**base, **{k: out.get(k) for k in
                    ("count", "scanned_at", "platform", "sources",
                     "errors")}}
        if action == "launch":
            out = run("launch", name=name, args=args,
                      session=session)
        else:  # focus / kill
            out = run(action, target=target or name,
                      session=session)
        if not out.get("ok"):
            return _iaq_classify(out, action)
        return {**base, "result": out}
    except ValueError as exc:
        return _iaq_err(str(exc), action=action)
    except Exception as exc:  # noqa: BLE001 - honest upstream
        return _iaq_err(f"{type(exc).__name__}: {exc}",
                        kind="upstream", action=action)


def _iaq_classify(out, action):
    msg = str(out.get("error") or "installed-apps failed")
    if out.get("candidates"):
        kind = "bad_input"
    elif "no installed app" in msg or "no running" in msg:
        kind = "not_found"
    elif "cannot be launched" in msg or "no desktop session" in msg:
        kind = "unavailable"
    else:
        kind = "upstream"
    extra = ({"candidates": out["candidates"]}
             if out.get("candidates") else {})
    return _iaq_err(msg, kind=kind, action=action, **extra)


def format_installed_apps_query(out):
    if not out.get("ok"):
        return f"Installed apps: {out.get('error', 'failed')}"
    a = out.get("action")
    if a in ("home", "actions"):
        return "\n".join(f"{s['name']} — {s['does']}"
                         for s in out["catalogue"])
    if a in ("list", "search"):
        if not out["apps"]:
            return "No installed apps match."
        cache = out.get("cache") or {}
        head = (f"{out['total']} installed apps"
                + (" (cache stale)" if cache.get("stale") else "")
                + ":")
        return "\n".join([head] + [
            f"{app.get('name')}"
            + (f" {app['version']}" if app.get("version") else "")
            + (f" [{app['source']}]" if app.get("source") else "")
            for app in out["apps"]])
    if a == "running":
        if not out["instances"]:
            return "Nothing inventoried is running."
        return "\n".join(
            f"{i.get('name') or i.get('app') or 'app'} "
            f"pid={i.get('pid')}" for i in out["instances"])
    if a == "status":
        st = out.get("status") or {}
        cache = st.get("cache") or {}
        return (f"Installed-apps cache: {cache.get('count', 0)} apps "
                f"on {st.get('platform')}, "
                f"{'stale' if cache.get('stale') else 'fresh'}, "
                f"TTL {st.get('ttl_seconds')}s.")
    if a == "refresh":
        return (f"Re-scanned {out.get('platform')}: "
                f"{out.get('count', 0)} apps at "
                f"{out.get('scanned_at')}.")
    result = out.get("result") or {}
    return str(result.get("summary") or result.get("message")
               or f"{a} done.")
