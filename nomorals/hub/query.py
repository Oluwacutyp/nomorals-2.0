"""Wave 233 parity composition: ``hub_query``.

The device-hub organ (``server`` mesh+sync+shard HTTP listener,
``control`` discovery/routing/governed gateway/hash-chained
receipts, ``department`` corporation) behind one composed query:
status/home/actions/routes/config/discover/describe/receipts/
verify_chain/gateway_servers/openapi_servers/capabilities/
doctor/health/metrics/learning/lanes/department/qa reads
(paged, creating nothing) and route/gateway_call/openapi_import/
openapi_unregister/call_openapi/serve_skill/serve/stop writes
(POST-only, so a goal, tool args, an OpenAPI document or a hub
token never rides a query string).  The brain tools
(``hub_server`` / ``hub_department``), the ``nm hubserver`` CLI
and the ``/hubserver`` chat board (Telegram + WhatsApp share the
handler; NOT the MediaHub ``/hub``) delegate to this same query,
legacy shapes kept at those surfaces.

Validation runs before any store, socket or network is touched;
garbage types, bare-string args/doc, ``"false"`` truthiness
(execute/confirm), bool-as-number and falsy-zero laundering
(port 0 is a real ephemeral port, limit 0 is refused, never
widened) refuse by name, and a field that does not belong to an
action is named, never silently ignored.  Reads create nothing:
a missing home database reads not-ready, the receipts table is
never created by a read, and a symlinked home/database is
refused.  A corrupt shared database is named unavailable and
never quarantined or emptied — it is the whole system's store,
not this organ's to move.  Owner-context only; no caller-sent
text, token, filesystem path or secret is echoed in an error.

Controls are owner sovereignty, anti-hijack and reliability
only (bearer token off loopback, rate/body/wait limits with an
owner unlimited ``0``); nothing here filters what the owner may
route, call or serve.
"""
from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path
from typing import Any

__all__ = ["HUB_QUERY_ACTIONS", "hub_is_write", "hub_query",
           "format_hub_query"]

HUB_QUERY_ACTIONS = (
    "status", "home", "actions", "routes", "config", "discover",
    "describe", "receipts", "verify_chain", "gateway_servers",
    "openapi_servers", "capabilities", "doctor", "health",
    "metrics", "learning", "lanes", "department", "qa",
    "route", "gateway_call", "openapi_import",
    "openapi_unregister", "call_openapi", "serve_skill",
    "serve", "stop")
_HQ_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "help": "actions", "verify": "verify_chain",
               "gateway": "gateway_servers",
               "openapi": "openapi_servers", "start": "serve"}
_HQ_WRITE_ACTIONS = frozenset((
    "route", "gateway_call", "openapi_import",
    "openapi_unregister", "call_openapi", "serve_skill",
    "serve", "stop"))
_HQ_SOURCE = (
    "Devon hub organ (nomorals.hub — device hub server + "
    "control plane discovery/routing/gateway/receipts)")
_DESCRIBE_KINDS = ("tool", "mcp_server", "a2a_agent", "skill",
                   "delegation", "mesh_node", "job")
_HQ_FIELDS = {
    "query": ("actions", "routes", "discover", "capabilities",
              "department", "gateway_servers", "openapi_servers"),
    "kind": ("describe",),
    "name": ("describe", "openapi_import", "openapi_unregister",
             "serve_skill"),
    "goal": ("route",),
    "server": ("gateway_call",),
    "tool": ("gateway_call", "call_openapi"),
    "args": ("route", "gateway_call", "call_openapi"),
    "doc": ("openapi_import", "call_openapi"),
    "execute": ("route",),
    "host": ("serve",),
    "port": ("serve",),
    "token": ("serve",),
    "confirm": ("stop",),
    "max_body_bytes": ("serve",),
    "pull_max_limit": ("serve",),
}
_HQ_STR_FIELDS = ("query", "kind", "name", "goal", "server",
                  "tool", "host", "token")
_HQ_INT_FIELDS = ("port", "max_body_bytes", "pull_max_limit")
_SECRET_KEYS = ("token", "password", "secret", "api_key",
                "authorization", "auth", "env", "path", "home")


def hub_is_write(action: Any) -> bool:
    """True when the action writes / is POST-only."""
    if not isinstance(action, str):
        return False
    act = action.strip().lower().replace("-", "_")
    return _HQ_ALIASES.get(act, act) in _HQ_WRITE_ACTIONS


def _home_from_context(context: Any) -> str | None:
    settings = getattr(context, "settings", None) if context else None
    candidates = []
    if settings is not None:
        candidates += [getattr(settings, "home_path", None),
                       getattr(settings, "home", None),
                       getattr(settings, "workspace_dir", None)]
    if context is not None:
        candidates.append(getattr(context, "home", None))
    for home in candidates:
        if isinstance(home, (str, Path)) and str(home).strip() \
                and "\x00" not in str(home):
            return os.path.expanduser(str(home).strip())
    return None


def _resolve_home(context: Any, home: Any = None) -> str:
    if isinstance(home, (str, Path)) and str(home).strip():
        return os.path.expanduser(str(home).strip())
    from_context = _home_from_context(context)
    if from_context:
        return from_context
    for name in ("NM_HOME", "NOMORALS_HOME"):
        env = (os.environ.get(name) or "").strip()
        if env:
            return os.path.expanduser(env)
    return os.path.expanduser("~/.nomorals")


def _hq_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _HQ_SOURCE, **extra}
    out["reply"] = format_hub_query(out)
    return out


def _hq_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _scrub(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _scrub(item) for key, item in value.items()
                if key.lower() not in _SECRET_KEYS}
    if isinstance(value, (list, tuple)):
        return [_scrub(item) for item in value]
    if isinstance(value, str):
        cleaned = re.sub(r"/(?:[\w.\-]+/)+[\w.\-]*", "<path>", value)
        return re.sub(r"'[^']*'", "'<value>'", cleaned)
    return value


def _db_state(home: Path):
    """(state, path): missing|ready|corrupt|refused, read-only."""
    db_path = home / "nomorals.db"
    if home.is_symlink() or db_path.is_symlink():
        return "refused", db_path
    if not db_path.is_file():
        return "missing", db_path
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            integrity = conn.execute(
                "PRAGMA integrity_check").fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error:
        return "corrupt", db_path
    return ("ready" if integrity == "ok" else "corrupt"), db_path


def _receipts_exist(db_path: Path) -> bool:
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            row = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name='control_receipts'").fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return False
    return row is not None


def _plane(context: Any, home: Path, db_state: str,
           db_path: Path):
    """ControlPlane over live context pieces; db only if it
    already exists and is sound (reads create nothing)."""
    from .control import ControlPlane
    registry = None
    settings = None
    db = None
    if context is not None:
        registry = getattr(context, "registry", None) or getattr(
            context, "tools", None)
        settings = getattr(context, "settings", None)
        db = getattr(context, "db", None)
    if db is None and db_state == "ready":
        from ..storage.db import Database
        db = Database(str(db_path))
    return ControlPlane(registry=registry, settings=settings,
                        db=db, actor="owner")


def hub_query(action: str = "status", *, query: Any = "",
              kind: Any = None, name: Any = None, goal: Any = None,
              server: Any = None, tool: Any = None, args: Any = None,
              doc: Any = None, execute: Any = None, host: Any = None,
              port: Any = None, token: Any = None,
              confirm: Any = None, max_body_bytes: Any = None,
              pull_max_limit: Any = None, actor: Any = None,
              limit: Any = 20, offset: Any = 0, home: Any = None,
              context: Any = None) -> dict[str, Any]:
    """Compose the hub organ exactly.  ``limit``/``offset`` page
    every list with count/total/has_more.  Validation runs before
    any store/socket/network; reads create nothing; route/
    gateway_call/openapi_import/openapi_unregister/call_openapi/
    serve_skill/serve/stop are the writes (POST-only)."""
    if action is not None and not isinstance(action, str):
        return _hq_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _HQ_ALIASES.get(raw, raw)
    if action not in HUB_QUERY_ACTIONS:
        return _hq_err("unknown hub action — "
                       + " | ".join(HUB_QUERY_ACTIONS), action=action)
    for fname, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _hq_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _hq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if home is not None and (not isinstance(home, (str, Path))
                             or not str(home).strip()
                             or "\x00" in str(home)):
        return _hq_err("home must be a non-blank path",
                       action=action)
    if actor is not None:
        if not isinstance(actor, str):
            return _hq_err("actor must be a string", action=action)
        if actor.strip() != "owner":
            return _hq_err("the device hub is owner-context only "
                           "— actor refused", kind="refused",
                           action=action)
    supplied = {"query": query, "kind": kind, "name": name,
                "goal": goal, "server": server, "tool": tool,
                "args": args, "doc": doc, "execute": execute,
                "host": host, "port": port, "token": token,
                "confirm": confirm,
                "max_body_bytes": max_body_bytes,
                "pull_max_limit": pull_max_limit}
    for fname, allowed in _HQ_FIELDS.items():
        val = supplied[fname]
        if val is None:
            continue
        if fname in _HQ_STR_FIELDS:
            if not isinstance(val, str):
                return _hq_err(f"{fname} must be a string",
                               action=action)
            if val.strip() and action not in allowed:
                return _hq_err(
                    f"{fname} does not belong to hub {action}",
                    action=action)
        elif fname in _HQ_INT_FIELDS:
            if isinstance(val, bool) or not isinstance(val, int):
                return _hq_err(f"{fname} must be an integer",
                               action=action)
            if action not in allowed:
                return _hq_err(
                    f"{fname} does not belong to hub {action}",
                    action=action)
        elif fname in ("args", "doc"):
            if isinstance(val, str) or not isinstance(val, dict):
                return _hq_err(f"{fname} must be an object",
                               action=action)
            if val and action not in allowed:
                return _hq_err(
                    f"{fname} does not belong to hub {action}",
                    action=action)
        elif fname in ("execute", "confirm"):
            if not isinstance(val, bool):
                return _hq_err(
                    f"{fname} must be a boolean (true/false, "
                    "never a string)", action=action)
            if action not in allowed:
                return _hq_err(
                    f"{fname} does not belong to hub {action}",
                    action=action)
    # Per-action required fields, still before any touch.
    q = (query or "").strip()
    if action == "describe":
        if not (kind or "").strip() or not (name or "").strip():
            return _hq_err("describe needs kind and name",
                           action=action)
        if kind.strip().lower() not in _DESCRIBE_KINDS:
            return _hq_err("kind must be one of "
                           + " | ".join(_DESCRIBE_KINDS),
                           action=action)
    if action == "route" and not (goal or "").strip():
        return _hq_err("route needs a goal", action=action)
    if action == "gateway_call" and (
            not (server or "").strip() or not (tool or "").strip()):
        return _hq_err("gateway_call needs server and tool",
                       action=action)
    if action == "openapi_import" and not doc:
        return _hq_err("openapi_import needs a doc object",
                       action=action)
    if action == "openapi_unregister" and not (name or "").strip():
        return _hq_err("openapi_unregister needs a name",
                       action=action)
    if action == "call_openapi" and (
            not doc or not (tool or "").strip()):
        return _hq_err("call_openapi needs doc and tool",
                       action=action)
    if action == "serve_skill" and not (name or "").strip():
        return _hq_err("serve_skill needs a name", action=action)
    if action == "serve":
        if port is not None and not 0 <= port <= 65535:
            return _hq_err("port must be 0-65535 (0 = ephemeral)",
                           action=action)
        for fname, val in (("max_body_bytes", max_body_bytes),
                           ("pull_max_limit", pull_max_limit)):
            if val is not None and val < 0:
                return _hq_err(f"{fname} must be >= 0 "
                               "(0 = unlimited)", action=action)
        if host is not None and host.strip() and any(
                c in host for c in " \t/"):
            return _hq_err("host must be a hostname or address",
                           action=action)
    if action == "stop" and confirm is not True:
        return _hq_err("stop needs confirm=true", action=action)

    home_path = Path(_resolve_home(context, home))
    db_state, db_path = _db_state(home_path)
    if db_state == "refused":
        return _hq_err("hub home/database is a symlink — refused",
                       kind="refused", action=action)
    if db_state == "corrupt" and action not in (
            "home", "actions", "routes", "config", "capabilities",
            "health", "metrics", "learning", "lanes",
            "department", "qa", "openapi_servers"):
        return _hq_err(
            "shared database is corrupt — named unavailable, "
            "never quarantined or emptied by the hub organ",
            kind="unavailable", action=action)

    def done(payload: dict[str, Any]) -> dict[str, Any]:
        out = {"ok": True, "action": action, "source": _HQ_SOURCE,
               **payload}
        out["reply"] = format_hub_query(out)
        return out

    try:
        if action == "home":
            return done({"home": str(home_path),
                         "ready": db_state == "ready",
                         "db_state": db_state})
        if action in ("actions", "capabilities"):
            rows = [{"name": a, "write": hub_is_write(a)}
                    for a in HUB_QUERY_ACTIONS
                    if not q or q.lower() in a]
            page, meta = _hq_page(rows, limit, offset)
            return done({"catalogue": page, **meta})
        if action == "routes":
            from .server import ROUTE_INDEX
            rows = [r for r in ROUTE_INDEX
                    if not q or q.lower() in r.lower()]
            page, meta = _hq_page(rows, limit, offset)
            return done({"routes": page, **meta})
        if action == "config":
            from ..tools.hub_server import hub_server
            return done(_scrub(hub_server("config")))
        if action in ("health", "metrics", "learning", "lanes",
                      "department", "qa", "doctor"):
            from . import department as dept
            if action == "health":
                return done({"health": _scrub(dept.health())})
            if action == "metrics":
                return done({"metrics": _scrub(dept.metrics())})
            if action == "learning":
                return done({"learning": _scrub(
                    dept.learning_stats())})
            if action == "lanes":
                return done({"lanes": {
                    "workers": dept.resolve_workers(),
                    "owner_override_env": "NM_HUB_WORKERS",
                    "capability_invariant": True}})
            if action == "department":
                rows = [{"name": k, **v} for k, v in
                        dept.SPECIALISTS.items()
                        if not q or q.lower() in k]
                page, meta = _hq_page(rows, limit, offset)
                return done({"specialists": page,
                             "actions": list(dept.ACTIONS), **meta})
            if action == "qa":
                qa = dept.qa_self_check()
                return done({"qa": _scrub(qa),
                             "qa_ok": bool(qa.get("ok"))})
            from .server import ROUTE_INDEX, hub_config
            health = dept.health()
            return done({"doctor": {
                "status": health.get("status"),
                "db_state": db_state,
                "ready": db_state == "ready",
                "routes": len(ROUTE_INDEX),
                "config": hub_config(),
                "receipts_table": _receipts_exist(db_path)
                if db_state == "ready" else False,
                "broken_specialists": health.get(
                    "broken_specialists", {})}})
        if action == "status":
            from ..tools.hub_server import hub_server
            out = _scrub(hub_server("status"))
            out.update({"ready": db_state == "ready",
                        "db_state": db_state})
            return done(out)
        if action in ("serve", "stop"):
            from ..tools.hub_server import hub_server
            if action == "stop":
                return done(_scrub(hub_server("stop")))
            params: dict[str, Any] = {}
            if host and host.strip():
                params["host"] = host.strip()
            if port is not None:
                params["port"] = port
            if token:
                params["token"] = token
            if max_body_bytes is not None:
                params["max_body_bytes"] = max_body_bytes
            if pull_max_limit is not None:
                params["pull_max_limit"] = pull_max_limit
            out = _scrub(hub_server("serve", params=params,
                                    home=str(home_path)))
            return done(out)
        # Control-plane actions.
        plane = _plane(context, home_path, db_state, db_path)
        if action == "discover":
            found = plane.discover()
            sections = found.get("sections", {})
            rows = [{"name": k,
                     "available": bool(v.get("available")),
                     "count": v.get("count")}
                    for k, v in sorted(sections.items())
                    if isinstance(v, dict)
                    and (not q or q.lower() in k)]
            page, meta = _hq_page(rows, limit, offset)
            return done({"sections": page,
                         "detail": _scrub(sections), **meta})
        if action == "describe":
            from .control import ControlError
            try:
                detail = plane.describe(
                    kind.strip().lower(), name.strip())
            except ControlError as exc:
                msg = str(exc)
                kind_err = "not_found" if msg.startswith("no ") \
                    else "unavailable"
                return _hq_err(
                    "no such hub entry" if kind_err == "not_found"
                    else "hub entry unavailable in this context",
                    kind=kind_err, action=action)
            return done({"describe": _scrub(detail)})
        if action in ("receipts", "verify_chain"):
            if db_state != "ready" or not _receipts_exist(db_path) \
                    and getattr(context, "db", None) is None:
                return done({"ready": False, "receipts": [],
                             "count": 0, "total": 0,
                             "has_more": False,
                             "note": "no receipts yet — reads "
                                     "create nothing"})
            if action == "verify_chain":
                return done({"verify": _scrub(
                    plane.verify_chain(limit=0))})
            rows = plane.list_receipts(limit=offset + limit)
            total_rows = plane.list_receipts(limit=100000)
            page = rows[offset:offset + limit]
            return done({"receipts": _scrub(page),
                         "count": len(page),
                         "total": len(total_rows),
                         "has_more": offset + len(page)
                         < len(total_rows)})
        if action == "gateway_servers":
            rows = [r for r in plane.gateway_servers()
                    if not q or q.lower() in str(
                        r.get("name", "")).lower()]
            page, meta = _hq_page(_scrub(rows), limit, offset)
            return done({"servers": page, **meta})
        if action == "openapi_servers":
            rows = [r for r in plane.openapi_servers()
                    if not q or q.lower() in r.lower()]
            page, meta = _hq_page(rows, limit, offset)
            return done({"servers": page, **meta})
        if action == "route":
            out = plane.route(goal.strip(),
                              execute=bool(execute),
                              args=args or None, limit=limit)
            if not out.get("ok"):
                return _hq_err(
                    "nothing granted to route to"
                    if out.get("candidates") else
                    "nothing to route to",
                    kind="refused" if out.get("candidates")
                    else "not_found", action=action,
                    candidates=_scrub(out.get("candidates", [])))
            return done({"route": _scrub(out)})
        if action == "gateway_call":
            from .control import ControlError
            try:
                out = plane.gateway_call(
                    server.strip(), tool.strip(), args or {})
            except ControlError:
                return _hq_err(
                    "gateway call refused or unavailable",
                    kind="refused", action=action)
            return done({"result": _scrub(out)})
        if action == "openapi_import":
            out = plane.openapi_import(doc, name=(name or "").strip())
            page, meta = _hq_page(_scrub(out.get("tools", [])),
                                  limit, offset)
            return done({"server": out.get("server"),
                         "tools": page, **meta})
        if action == "openapi_unregister":
            out = plane.openapi_unregister(name.strip())
            if not out.get("ok"):
                return _hq_err("no such imported OpenAPI server",
                               kind="not_found", action=action)
            return done({"server": out.get("server"),
                         "servers": out.get("servers", [])})
        if action == "call_openapi":
            from .control import ControlError
            try:
                out = plane.call_openapi_tool(
                    doc, tool.strip(), args or {})
            except ControlError:
                return _hq_err(
                    "OpenAPI call refused or unavailable",
                    kind="refused", action=action)
            return done({"result": _scrub(out)})
        if action == "serve_skill":
            from .control import ControlError
            try:
                out = plane.serve_skill(name.strip())
            except ControlError as exc:
                kind_err = "not_found" if str(exc).startswith(
                    "no skill") else "unavailable"
                return _hq_err("no such installed skill"
                               if kind_err == "not_found" else
                               "skill registry unavailable",
                               kind=kind_err, action=action)
            return done({"skill": _scrub(out)})
    except Exception:  # noqa: BLE001 - honest upstream, no echo
        return _hq_err("hub organ failure", kind="upstream",
                       action=action)
    return _hq_err("unhandled hub action", kind="upstream",
                   action=action)  # pragma: no cover


def format_hub_query(out: dict[str, Any]) -> str:
    """Plain-words rendering shared by chat/CLI/brain surfaces."""
    if not out.get("ok"):
        return f"hub: {out.get('error', 'failed')}"
    action = out.get("action", "status")
    if action == "status":
        if not out.get("running"):
            return ("hubserver: not running in this process\n"
                    f"  {out.get('note', '')}").rstrip()
        return (f"hubserver: running\n  url: {out.get('url')}\n"
                f"  uptime: {out.get('uptime_seconds')}s")
    if action == "config":
        cfg = out.get("config", {})
        return ("hubserver limits (0 = unlimited):\n"
                f"  max body bytes: {cfg.get('max_body_bytes')}\n"
                f"  pull max limit: {cfg.get('pull_max_limit')}\n"
                f"  max wait: {cfg.get('max_wait_seconds')}s")
    if action == "serve":
        return (f"hubserver: serving on {out.get('url')}"
                + (" (already running)"
                   if out.get("already_running") else ""))
    if action == "stop":
        return (f"hubserver: stopped (was {out.get('was')})"
                if out.get("stopped") else
                "hubserver: not running in this process")
    if action in ("actions", "capabilities"):
        names = ", ".join(r["name"] for r in out.get("catalogue", []))
        return f"hub actions ({out.get('total', 0)}): {names}"
    if action == "routes":
        return (f"hub routes ({out.get('total', 0)}):\n"
                + "\n".join(out.get("routes", [])))
    total = out.get("total")
    if total is not None:
        return f"hub {action}: {out.get('count', 0)} of {total}"
    return f"hub {action}: ok"
