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

__all__ = ["register", "installed_apps", "installed_apps_sync"]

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
