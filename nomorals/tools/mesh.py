"""Mesh: the device mesh (nodes + durable task queue), as a brain tool.

A thin surface over :mod:`nomorals.mesh` — the organ owns presence
(ready → suspect → gone), the leased task queue, retry policies,
capability routing and shard peer composition; the tool only routes
arguments and shapes the reply. Local transport over the shared
database by default; pass ``hub_url`` (or set ``NM_HUB_URL``) to talk
to a remote hub over HTTP instead.

Wave 216 parity composition: ``mesh_query`` composes the same organ
exactly — no second registry, queue or peer store — behind
status/home/actions/errors/nodes/all_nodes/suspect/node/select/
pending/live/dead/orphans/progress/result/stats/ping/peers/
shard_status/department reads (paged, creating nothing: a read of a
missing database is an empty mesh, never a materialised one) and
register/heartbeat/deregister/labels/dispatch/dispatch_many/poll/
task_heartbeat/complete/fail/cancel/wait/retry_dead/prune/retarget/
reclaim/reap/peer_add/peer_remove/shard_attach/shard_submit/
shard_get/shard_ownership/shard_membership/shard_rebalance/
shard_retry_outbox writes (POST-only, so payloads, results, labels
and hub credentials never ride a query string and tasks are never
claimed from a GET). The brain tool, ``nm mesh`` CLI and ``/mesh``
chat verb delegate to the same query, legacy shapes kept. Actions
the hub HTTP transport does not expose answer honestly unavailable
over a hub instead of silently dropping fields.
"""

from __future__ import annotations

import json
import math
import os
import sqlite3
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ..core.policy import Capability
from ..mesh import (
    AuthError,
    CircuitOpen,
    HubUnreachable,
    HttpTransport,
    LocalTransport,
    MeshError,
    NodeSuspect,
    NodeUnknown,
    PayloadTooLarge,
    RetryPolicy,
    TaskCancelled,
    TaskExpired,
    TaskNotFound,
    TransportError,
)

__all__ = [
    "MESH_QUERY_ACTIONS",
    "format_mesh_query",
    "mesh",
    "mesh_is_write",
    "mesh_query",
    "mesh_sync",
    "register",
]

MESH_QUERY_ACTIONS = (
    "status", "home", "actions", "errors", "nodes", "all_nodes",
    "suspect", "node", "select", "pending", "live", "dead",
    "orphans", "progress", "result", "stats", "ping", "peers",
    "shard_status", "department",
    "register", "heartbeat", "deregister", "labels", "dispatch",
    "dispatch_many", "poll", "task_heartbeat", "complete", "fail",
    "cancel", "wait", "retry_dead", "prune", "retarget", "reclaim",
    "reap", "peer_add", "peer_remove", "shard_attach",
    "shard_submit", "shard_get", "shard_ownership",
    "shard_membership", "shard_rebalance", "shard_retry_outbox")
_MS_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "presence": "nodes", "all": "all_nodes",
               "queued": "pending", "dead_letter": "dead",
               "retry-dead": "retry_dead",
               "task-heartbeat": "task_heartbeat"}
_MS_WRITE_ACTIONS = frozenset(MESH_QUERY_ACTIONS[20:])
_MS_SOURCE = (
    "Devon mesh organ (nomorals.mesh — durable node registry with "
    "ready/suspect/gone presence, leased task queue with retry "
    "policies and capability routing, local/HTTP hub transports, "
    "shard peer composition; provenance the owner's own devices "
    "and tasks, hub answers labelled hub, never a fake presence)")
_ERROR_ROWS = (
    ("mesh_error", "upstream"), ("node_unknown", "not_found"),
    ("node_suspect", "unavailable"),
    ("transport_error", "upstream"),
    ("hub_unreachable", "unavailable"),
    ("auth_rejected", "refused"), ("circuit_open", "unavailable"),
    ("task_not_found", "not_found"),
    ("task_expired", "refused"), ("task_cancelled", "refused"),
    ("payload_too_large", "bad_input"))
# Actions the hub HTTP transport genuinely does not expose.
_HUB_UNSUPPORTED = frozenset({
    "all_nodes", "suspect", "node", "select", "pending", "live",
    "dead", "orphans", "progress", "stats", "deregister", "labels",
    "task_heartbeat", "cancel", "retry_dead", "prune", "retarget",
    "reclaim", "reap"})
_NODE_ACTIONS = ("node", "heartbeat", "deregister", "labels",
                 "poll", "pending", "live", "task_heartbeat")
_JOB_ACTIONS = ("progress", "result", "task_heartbeat", "complete",
                "fail", "cancel", "wait", "retry_dead")
_DISPATCH_ACTIONS = ("dispatch", "dispatch_many")
_SHARD_ATTACH_ACTIONS = (
    "shard_attach", "shard_submit", "shard_get", "shard_ownership",
    "shard_membership", "shard_rebalance", "shard_retry_outbox")
_MS_RELEVANCE = {
    "query": ("actions", "errors", "nodes", "all_nodes", "suspect",
              "select", "live", "dead", "orphans", "peers"),
    "node": _NODE_ACTIONS + ("register",) + _SHARD_ATTACH_ACTIONS,
    "name": ("register",), "platform": ("register",),
    "capabilities": ("register", "select"),
    "labels": ("register", "labels", "select"),
    "info": ("heartbeat",),
    "task_type": _DISPATCH_ACTIONS,
    "payload": _DISPATCH_ACTIONS + ("shard_submit",),
    "payloads": ("dispatch_many",),
    "origin_node": _DISPATCH_ACTIONS,
    "target_node": _DISPATCH_ACTIONS,
    "priority": _DISPATCH_ACTIONS, "delay": _DISPATCH_ACTIONS,
    "max_attempts": _DISPATCH_ACTIONS,
    "dedupe_key": ("dispatch",),
    "expire_after": _DISPATCH_ACTIONS,
    "target_capabilities": _DISPATCH_ACTIONS,
    "target_labels": _DISPATCH_ACTIONS,
    "retry_policy": ("dispatch",), "max_depth": ("dispatch",),
    "batch": ("poll",), "wait": ("poll",),
    "lease_seconds": ("poll",),
    "job_id": _JOB_ACTIONS, "result": ("complete",),
    "error": ("fail",), "retry": ("fail",),
    "lease_token": ("complete", "fail"),
    "detail": ("task_heartbeat",),
    "extend_seconds": ("task_heartbeat",),
    "stale_after": ("nodes", "suspect", "select", "prune"),
    "prune_after": ("suspect",),
    "retarget": ("prune",), "to_node": ("retarget",),
    "peers": ("peers", "shard_status") + _SHARD_ATTACH_ACTIONS,
    "peer_node": ("peer_add", "peer_remove"),
    "peer_url": ("peer_add",),
    "probe": ("peers", "shard_status"),
    "key": ("shard_submit", "shard_get"),
    "owner": ("shard_submit",), "force_owner": ("shard_submit",),
    "force": ("shard_rebalance",),
    "timeout": ("wait", "shard_status", "peers")
    + _SHARD_ATTACH_ACTIONS,
}
_UNSET = object()


def mesh_is_write(action: Any) -> bool:
    """True when the action mutates the mesh, claims tasks or
    carries content/credentials (POST-only)."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _MS_ALIASES.get(act, act) in _MS_WRITE_ACTIONS


def _home_from_context(context: Any) -> str | None:
    settings = getattr(context, "settings", None) if context else None
    if settings is None:
        return None
    home = getattr(settings, "home_path", None) or getattr(
        settings, "home", None)
    if isinstance(home, (str, os.PathLike)) and str(home).strip():
        return os.path.expanduser(os.fspath(home))
    return None


def _resolve_home(context: Any, home: Any = None) -> str:
    """Explicit home, then the context's, then a non-blank
    NM_HOME, then ~/.nomorals. A blank NM_HOME is no home at
    all, never a relative folder named spaces."""
    from ..core.failure_store import home_dir

    if isinstance(home, (str, os.PathLike)) and str(home).strip():
        return str(home_dir(os.fspath(home).strip()))
    from_context = _home_from_context(context)
    if from_context:
        return str(home_dir(from_context))
    env = (os.environ.get("NM_HOME") or "").strip()
    if env:
        return str(home_dir(env))
    return str(home_dir("~/.nomorals"))


def _ms_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _MS_SOURCE, **extra}
    out["reply"] = format_mesh_query(out)
    return out


def _ms_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _finite(value: Any) -> bool:
    return (not isinstance(value, bool)
            and isinstance(value, (int, float))
            and math.isfinite(value))


def _json_safe(value: Any) -> bool:
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError):
        return False
    return True


def _str_list(value: Any) -> bool:
    return (isinstance(value, list)
            and all(isinstance(v, str) and v.strip() for v in value))


def _str_map(value: Any) -> bool:
    return (isinstance(value, dict)
            and all(isinstance(k, str) and k.strip()
                    and isinstance(v, str)
                    for k, v in value.items()))


def _scrub(text: Any, secrets: tuple[str, ...] = ()) -> str:
    out = str(text or "")
    for secret in secrets:
        if secret:
            out = out.replace(secret, "that credential")
    for prefix in (str(Path.home()), os.getcwd()):
        if prefix and prefix != "/":
            out = out.replace(prefix + "/", "").replace(
                prefix, "that path")
    return out


def mesh_query(action: str = "status", *, query: str = "",
               node: str = "", name: str = "", platform: str = "",
               capabilities: Any = None, labels: Any = None,
               info: Any = None, task_type: str = "",
               payload: Any = None, payloads: Any = None,
               origin_node: str = "", target_node: str = "",
               priority: Any = None, delay: Any = None,
               max_attempts: Any = None, dedupe_key: str = "",
               expire_after: Any = None,
               target_capabilities: Any = None,
               target_labels: Any = None, retry_policy: Any = None,
               max_depth: Any = None, batch: Any = None,
               wait: Any = None, lease_seconds: Any = None,
               job_id: str = "", result: Any = _UNSET,
               error: str = "", retry: Any = None,
               lease_token: str = "", detail: Any = None,
               extend_seconds: Any = None, stale_after: Any = None,
               prune_after: Any = None, retarget: Any = None,
               to_node: str = "", hub_url: str = "", token: str = "",
               timeout: Any = None, peers: Any = None,
               peer_node: str = "", peer_url: str = "",
               probe: Any = None, key: str = "", owner: Any = None,
               force_owner: str = "", force: Any = None,
               limit: Any = 20, offset: Any = 0, home: Any = None,
               context: Any = None) -> dict[str, Any]:
    """Compose the mesh organ exactly. ``limit``/``offset`` page
    every list with count/total/has_more and no repeat or skip.
    Validation runs before any database, hub or peer file is
    touched; reads create nothing."""
    if action is not None and not isinstance(action, str):
        return _ms_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _MS_ALIASES.get(raw, raw)
    if action not in MESH_QUERY_ACTIONS:
        return _ms_err(
            "unknown mesh action — one of "
            f"{', '.join(MESH_QUERY_ACTIONS)}", action=action)
    for fname, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _ms_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _ms_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if home is not None and (not isinstance(
            home, (str, os.PathLike)) or not str(home).strip()):
        return _ms_err("home must be a non-blank path",
                       action=action)
    fields: dict[str, Any] = {
        "query": query, "node": node, "name": name,
        "platform": platform, "capabilities": capabilities,
        "labels": labels, "info": info, "task_type": task_type,
        "payload": payload, "payloads": payloads,
        "origin_node": origin_node, "target_node": target_node,
        "priority": priority, "delay": delay,
        "max_attempts": max_attempts, "dedupe_key": dedupe_key,
        "expire_after": expire_after,
        "target_capabilities": target_capabilities,
        "target_labels": target_labels,
        "retry_policy": retry_policy, "max_depth": max_depth,
        "batch": batch, "wait": wait,
        "lease_seconds": lease_seconds, "job_id": job_id,
        "result": None if result is _UNSET else result,
        "error": error, "retry": retry,
        "lease_token": lease_token, "detail": detail,
        "extend_seconds": extend_seconds,
        "stale_after": stale_after, "prune_after": prune_after,
        "retarget": retarget, "to_node": to_node,
        "peers": peers, "peer_node": peer_node,
        "peer_url": peer_url, "probe": probe, "key": key,
        "owner": owner, "force_owner": force_owner,
        "force": force, "timeout": timeout}
    for fname in ("query", "node", "name", "platform", "task_type",
                  "origin_node", "target_node", "dedupe_key",
                  "job_id", "error", "lease_token", "to_node",
                  "peer_node", "peer_url", "key", "force_owner"):
        value = fields[fname]
        if value is not None and not isinstance(value, str):
            return _ms_err(f"{fname} must be a string",
                           action=action)
        fields[fname] = (value or "").strip()
    for fname, value in (("hub_url", hub_url), ("token", token)):
        if value is not None and not isinstance(value, str):
            return _ms_err(f"{fname} must be a string",
                           action=action)
    hub_url = (hub_url or "").strip()
    token = (token or "").strip()
    # Silent-ignore fix: a field that does not belong to the
    # action refuses instead of being quietly dropped.
    for fname, actions in _MS_RELEVANCE.items():
        value = fields[fname]
        present = value not in (None, "", False) or (
            fname == "result" and result is not _UNSET) or (
            fname in ("retry", "retarget", "probe", "owner")
            and value is not None)
        if present and action not in actions:
            return _ms_err(
                f"{fname} does not belong to mesh {action}",
                action=action)
    # ── typed field validation, before anything is touched ──
    for fname in ("capabilities", "target_capabilities"):
        if fields[fname] is not None and not _str_list(fields[fname]):
            return _ms_err(
                f"{fname} must be a list of non-blank strings "
                "(a bare string never char-splits)", action=action)
    for fname in ("labels", "target_labels"):
        if fields[fname] is not None and not _str_map(fields[fname]):
            return _ms_err(
                f"{fname} must be an object mapping strings to "
                "strings", action=action)
    for fname in ("info", "detail", "payload"):
        value = fields[fname]
        if value is not None and not isinstance(value, dict):
            return _ms_err(f"{fname} must be an object",
                           action=action)
        if value is not None and not _json_safe(value):
            return _ms_err(
                f"{fname} must be JSON-safe (no NaN/inf/bytes)",
                action=action)
    if action == "complete" and not _json_safe(fields["result"]):
        return _ms_err("result must be JSON-safe (no NaN/inf/bytes)",
                       action=action)
    for fname in ("retry", "retarget", "probe", "owner"):
        if fields[fname] is not None and not isinstance(
                fields[fname], bool):
            return _ms_err(
                f"{fname} must be a boolean "
                "(\"false\" is not truthy here)", action=action)
    for fname, minimum in (("priority", None), ("max_attempts", 1),
                           ("max_depth", 1), ("batch", 1)):
        value = fields[fname]
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, int):
            return _ms_err(f"{fname} must be an integer",
                           action=action)
        if minimum is not None and value < minimum:
            return _ms_err(
                f"{fname} must be >= {minimum} "
                "(0 is refused, never widened)", action=action)
    for fname, rule in (("delay", ">= 0"), ("wait", ">= 0"),
                        ("timeout", ">= 0"),
                        ("expire_after", "> 0"),
                        ("lease_seconds", "> 0"),
                        ("extend_seconds", "> 0"),
                        ("stale_after", "> 0"),
                        ("prune_after", "> 0")):
        value = fields[fname]
        if value is None:
            continue
        if not _finite(value) or (value < 0 if rule == ">= 0"
                                  else value <= 0):
            return _ms_err(
                f"{fname} must be a finite number {rule}"
                + (" (0 is real)" if rule == ">= 0"
                   else " (0 is refused, never widened)"),
                action=action)
    if retry_policy is not None:
        try:
            policy = RetryPolicy.from_dict(retry_policy)
        except ValueError as exc:
            return _ms_err(str(exc), action=action)
        if policy is None:
            return _ms_err("retry_policy must be a non-empty object",
                           action=action)
    else:
        policy = None
    if payloads is not None:
        if not isinstance(payloads, list) or not payloads or any(
                not isinstance(p, dict) or not _json_safe(p)
                for p in payloads):
            return _ms_err(
                "payloads must be a non-empty list of JSON-safe "
                "objects", action=action)
    if peers is not None and not isinstance(peers, (str, dict)):
        return _ms_err("peers must be a node=url spec or an object",
                       action=action)
    if isinstance(peers, dict) and not _str_map(peers):
        return _ms_err("peers must map strings to strings",
                       action=action)
    force_map: dict[int, str] | None = None
    if force is not None:
        if not isinstance(force, dict) or not force:
            return _ms_err(
                "force must be an object mapping shard to node",
                action=action)
        force_map = {}
        for shard_key, shard_node in force.items():
            try:
                shard_id = int(shard_key)
            except (TypeError, ValueError):
                return _ms_err("force keys must be shard integers",
                               action=action)
            if isinstance(shard_key, bool) or shard_id < 0 or not \
                    isinstance(shard_node, str) or not shard_node.strip():
                return _ms_err(
                    "force must map shard integers >= 0 to nodes",
                    action=action)
            force_map[shard_id] = shard_node.strip()
    # ── per-action required fields ──
    if action == "register" and not (fields["name"] or fields["node"]):
        fields["name"] = "devon"
    if action in ("node", "heartbeat", "deregister", "labels",
                  "poll", "task_heartbeat") and not fields["node"]:
        return _ms_err(f"{action} needs node=<node-id>",
                       action=action)
    if action == "labels" and labels is None:
        return _ms_err("labels needs labels=<object>", action=action)
    if action in _JOB_ACTIONS and not fields["job_id"]:
        return _ms_err(f"{action} needs job_id", action=action)
    if action in _DISPATCH_ACTIONS:
        if not fields["task_type"]:
            return _ms_err("dispatch needs task_type", action=action)
        if fields["target_node"] and (
                target_capabilities or target_labels):
            return _ms_err(
                "target_node and target_capabilities/target_labels "
                "are mutually exclusive", action=action)
    if action == "dispatch_many" and payloads is None:
        return _ms_err("dispatch_many needs payloads", action=action)
    if action == "peer_add" and not (fields["peer_node"]
                                     and fields["peer_url"]):
        return _ms_err("peer_add needs peer_node and peer_url",
                       action=action)
    if action == "peer_remove" and not fields["peer_node"]:
        return _ms_err("peer_remove needs peer_node", action=action)
    if action in ("shard_submit", "shard_get") and not fields["key"]:
        return _ms_err(f"{action} needs key", action=action)
    for fname in ("peer_url",):
        if fields[fname]:
            parsed = urlparse(fields[fname])
            if parsed.scheme not in ("http", "https") \
                    or not parsed.netloc:
                return _ms_err(
                    f"{fname} must be an http(s) URL", action=action)
    # Hub resolution: explicit > context hub > NM_HUB_URL.
    settings = getattr(context, "settings", None) if context else None
    hub_cfg = getattr(settings, "hub", None)
    ctx_hub = str(getattr(hub_cfg, "url", "") or "").strip()
    ctx_token = str(getattr(hub_cfg, "token", "") or "").strip()
    resolved_hub = hub_url or ctx_hub or (
        os.environ.get("NM_HUB_URL") or "").strip()
    resolved_token = token or ctx_token or (
        os.environ.get("NM_HUB_TOKEN") or "").strip()
    if resolved_hub:
        parsed = urlparse(resolved_hub)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return _ms_err("hub_url must be an http(s) URL",
                           action=action)
        if timeout is not None and timeout == 0 and action != "wait":
            return _ms_err(
                "timeout 0 cannot reach a hub (refused, never "
                "widened)", action=action)
    secrets = (resolved_token, resolved_hub)
    resolved_home = _resolve_home(context, home)
    needle = fields["query"].lower()
    is_write = action in _MS_WRITE_ACTIONS

    def base(**extra: Any) -> dict[str, Any]:
        out = {"ok": True, "action": action,
               "source": _MS_SOURCE, **extra}
        out["reply"] = format_mesh_query(out)
        return out

    def node_row(node_obj: Any) -> dict[str, Any]:
        row = node_obj.to_dict()
        row["presence"] = node_obj.presence()
        row["age_seconds"] = round(max(0.0, node_obj.age), 3)
        return row

    def task_row(task_obj: Any) -> dict[str, Any]:
        return task_obj.to_dict()

    def matches(row: dict[str, Any], *keys: str) -> bool:
        return not needle or any(
            needle in str(row.get(k, "")).lower() for k in keys)

    class _EmptyMesh(Exception):
        """Local read against a database that does not exist yet."""

    def _open_transport():
        """(transport, close) — reads never create the database,
        its tables, or the home folder."""
        if resolved_hub:
            hub_timeout = 15.0
            cfg_timeout = getattr(hub_cfg, "request_timeout", None)
            if _finite(cfg_timeout) and cfg_timeout > 0:
                hub_timeout = float(cfg_timeout)
            if timeout is not None and action not in (
                    "wait", "shard_status", "peers"):
                hub_timeout = float(timeout)
            transport = HttpTransport(
                resolved_hub, token=resolved_token,
                timeout=hub_timeout)
            return transport, transport.close
        ctx_db = getattr(context, "db", None) if context else None
        own_db = None
        if ctx_db is not None:
            db = ctx_db
        else:
            db_path = Path(resolved_home) / "nomorals.db"
            if db_path.is_symlink():
                raise MeshError(
                    "refusing to open the mesh database through "
                    "a symlink")
            if not db_path.is_file():
                if not is_write:
                    raise _EmptyMesh
                Path(resolved_home).mkdir(parents=True,
                                          exist_ok=True)
                from ..storage.db import Database
                own_db = Database(str(db_path))
            else:
                from ..storage.db import Database
                own_db = Database(str(db_path), readonly=not is_write)
            db = own_db
        try:
            if not is_write:
                rows = db.query(
                    "SELECT name FROM sqlite_master WHERE type='table' "
                    "AND name IN ('mesh_nodes', 'work_queue')")
                if len(rows) < 2:
                    raise _EmptyMesh
            transport = LocalTransport(
                db, ensure_schema=is_write)
        except BaseException:
            if own_db is not None:
                own_db.close()
            raise
        if own_db is not None:
            return transport, own_db.close
        return transport, (lambda: None)

    def _empty_result() -> dict[str, Any]:
        if action in ("node", "progress", "result"):
            return _ms_err(
                "no mesh database yet — nothing registered or "
                "queued", kind="not_found", action=action)
        if action == "ping":
            return _ms_err(
                "no mesh database yet — nothing to ping",
                kind="unavailable", action=action)
        if action == "status":
            return base(transport="local", home=resolved_home,
                        db_present=False, nodes=0, active_nodes=0,
                        pending=0, stats={"topics": {}, "totals": {}})
        if action == "pending":
            return base(tasks=[], pending_count=0,
                        **_ms_page([], limit, offset)[1])
        if action == "stats":
            return base(stats={"topics": {}, "totals": {}},
                        nodes=0, active_nodes=0)
        return base(nodes=[], tasks=[],
                    **_ms_page([], limit, offset)[1])

    try:
        if action == "home":
            return base(home=resolved_home,
                        home_exists=Path(resolved_home).is_dir(),
                        transport="hub" if resolved_hub else "local")
        if action == "actions":
            rows = [{"name": act,
                     "write": act in _MS_WRITE_ACTIONS}
                    for act in MESH_QUERY_ACTIONS if needle in act]
            page, paging = _ms_page(rows, limit, offset)
            return base(catalogue=page, post_only=sorted(
                _MS_WRITE_ACTIONS), **paging)
        if action == "errors":
            rows = [{"code": code, "error_kind": kind}
                    for code, kind in _ERROR_ROWS if needle in code]
            page, paging = _ms_page(rows, limit, offset)
            return base(errors=page, **paging)
        if action == "department":
            from ..mesh import department as dept
            status = dept.department_status()
            specialists = status["capability_matrix"].pop(
                "specialists", [])
            page, paging = _ms_page(specialists, limit, offset)
            return base(department=status, specialists=page,
                        **paging)
        if action in ("peers", "shard_status"):
            from ..mesh import composition as comp
            environ = dict(os.environ)
            environ["NM_HOME"] = resolved_home
            if action == "peers":
                found = comp.discover_peers(
                    peers, home=resolved_home, environ=environ)
                peer_map = found["peers"]
                probe_rows = []
                if probe:
                    probe_rows = comp.probe_peers(
                        peer_map, token=resolved_token,
                        timeout=float(timeout or 5.0))
                rows = [{"node_id": nid,
                         "url": _scrub_url(url),
                         "source": found["sources"].get(nid, "")}
                        for nid, url in sorted(peer_map.items())
                        if needle in nid.lower()
                        or needle in url.lower()]
                page, paging = _ms_page(rows, limit, offset)
                return base(
                    peers=page, probe=probe_rows,
                    candidates=[{**c, "url": _scrub_url(c["url"])}
                                for c in found["candidates"]],
                    registry_recovery=found["registry_recovery"],
                    **paging)
            status = comp.shard_status(
                peers=peers, home=resolved_home, environ=environ,
                token=resolved_token, probe=bool(probe),
                timeout=float(timeout or 5.0))
            status.pop("registry_path", None)
            status["peers"] = {k: _scrub_url(v) for k, v in
                               status.get("peers", {}).items()}
            status["candidates"] = [
                {**c, "url": _scrub_url(c["url"])}
                for c in status.get("candidates", [])]
            return base(shard=status)
        if action in ("peer_add", "peer_remove"):
            from ..mesh import composition as comp
            if action == "peer_add":
                peer_map = comp.register_peer(
                    fields["peer_node"], fields["peer_url"],
                    home=resolved_home)
                existed = None
            else:
                before = comp.load_peer_registry(
                    resolved_home)["peers"]
                existed = fields["peer_node"] in before
                peer_map = comp.unregister_peer(
                    fields["peer_node"], home=resolved_home)
            rows = [{"node_id": nid, "url": _scrub_url(url)}
                    for nid, url in sorted(peer_map.items())]
            page, paging = _ms_page(rows, limit, offset)
            return base(peers=page, existed=existed, **paging)
        if action in _SHARD_ATTACH_ACTIONS:
            return _shard_attach_action(
                action, fields, peers=peers, home=resolved_home,
                token=resolved_token, timeout=timeout,
                limit=limit, offset=offset, base=base,
                scrub=lambda t: _scrub(t, secrets))
        if resolved_hub and action in _HUB_UNSUPPORTED:
            return _ms_err(
                f"mesh {action} is not exposed by the hub "
                "transport — run it against the hub's local "
                "database instead", kind="unavailable",
                action=action)
        if resolved_hub and action == "poll" \
                and lease_seconds is not None:
            return _ms_err(
                "lease_seconds is not exposed by the hub "
                "transport", kind="unavailable", action=action)
        if resolved_hub and action == "nodes" \
                and stale_after is not None:
            return _ms_err(
                "stale_after is not exposed by the hub transport",
                kind="unavailable", action=action)
        try:
            transport, close = _open_transport()
        except _EmptyMesh:
            return _empty_result()
        try:
            return _run_transport_action(
                action, transport, fields, policy=policy,
                hub=bool(resolved_hub), home=resolved_home,
                limit=limit, offset=offset, needle=needle,
                base=base, node_row=node_row, task_row=task_row,
                matches=matches)
        finally:
            close()
    except (NodeUnknown, TaskNotFound) as exc:
        return _ms_err(_scrub(exc.message or str(exc), secrets),
                       kind="not_found", action=action,
                       mesh_code=exc.code)
    except (NodeSuspect, HubUnreachable, CircuitOpen) as exc:
        return _ms_err(_scrub(exc.message or str(exc), secrets),
                       kind="unavailable", action=action,
                       mesh_code=exc.code)
    except AuthError as exc:
        return _ms_err(_scrub(exc.message or str(exc), secrets),
                       kind="refused", action=action,
                       mesh_code=exc.code)
    except PayloadTooLarge as exc:
        return _ms_err(_scrub(exc.message or str(exc), secrets),
                       kind="bad_input", action=action,
                       mesh_code=exc.code)
    except (TaskExpired, TaskCancelled) as exc:
        return _ms_err(_scrub(exc.message or str(exc), secrets),
                       kind="refused", action=action,
                       mesh_code=exc.code)
    except TransportError as exc:
        return _ms_err(_scrub(exc.message or str(exc), secrets),
                       kind="upstream", action=action,
                       mesh_code=exc.code)
    except MeshError as exc:
        kind = ("refused" if "symlink" in str(exc)
                else "upstream")
        return _ms_err(_scrub(exc.message or str(exc), secrets),
                       kind=kind, action=action,
                       mesh_code=exc.code)
    except TimeoutError:
        return _ms_err("timed out waiting for the mesh task",
                       kind="unavailable", action=action,
                       mesh_code="timeout")
    except sqlite3.DatabaseError:
        return _ms_err(
            "the mesh database is corrupt or unreadable "
            "(stored bytes preserved)", kind="unavailable",
            action=action, mesh_code="corrupt_store")
    except ValueError as exc:
        return _ms_err(_scrub(str(exc), secrets),
                       kind="bad_input", action=action)
    except OSError:
        return _ms_err("the mesh store could not be reached",
                       kind="unavailable", action=action)
    except Exception as exc:  # noqa: BLE001 - honest report
        if "not a database" in str(exc) or "malformed" in str(exc):
            return _ms_err(
                "the mesh database is corrupt or unreadable "
                "(stored bytes preserved)", kind="unavailable",
                action=action, mesh_code="corrupt_store")
        return _ms_err(
            _scrub(str(exc) or "mesh failed", secrets)[:400],
            kind="upstream", action=action)


def _scrub_url(url: Any) -> str:
    """Peer/hub URL without userinfo, query or fragment secrets."""
    parsed = urlparse(str(url or ""))
    if not parsed.netloc:
        return _scrub(url)
    host = parsed.hostname or ""
    port = f":{parsed.port}" if parsed.port else ""
    return f"{parsed.scheme}://{host}{port}{parsed.path}"


def _run_transport_action(action, transport, f, *, policy, hub,
                          home, limit, offset, needle, base,
                          node_row, task_row, matches):
    local = isinstance(transport, LocalTransport)

    def nodes_page(objs, key="nodes"):
        rows = [node_row(n) for n in objs]
        rows = [r for r in rows
                if matches(r, "node_id", "name", "platform")]
        page, paging = _ms_page(rows, limit, offset)
        return base(**{key: page}, **paging)

    def tasks_page(objs):
        rows = [task_row(t) for t in objs]
        rows = [r for r in rows
                if matches(r, "job_id", "task_type", "target_node",
                           "origin_node", "status")]
        page, paging = _ms_page(rows, limit, offset)
        return base(tasks=page, **paging)

    if action == "status":
        active = transport.active_nodes()
        out = {"transport": "hub" if hub else "local",
               "home": home, "db_present": True,
               "active_nodes": len(active)}
        if local:
            out["nodes"] = len(transport.all_nodes())
            out["pending"] = transport.pending_count()
            out["stats"] = transport.stats()
        return base(**out)
    if action == "ping":
        return base(ping_seconds=transport.ping(),
                    transport="hub" if hub else "local")
    if action == "nodes":
        objs = (transport.nodes.list_active(
            stale_after=float(f["stale_after"]))
            if local and f["stale_after"] is not None
            else transport.active_nodes())
        return nodes_page(objs)
    if action == "all_nodes":
        return nodes_page(transport.all_nodes())
    if action == "suspect":
        return nodes_page(transport.nodes.list_suspect(
            stale_after=float(f["stale_after"] or 120.0),
            prune_after=float(f["prune_after"] or 1200.0)))
    if action == "node":
        found = transport.nodes.get(f["node"])
        if found is None:
            raise NodeUnknown(f"node not registered: {f['node']}")
        return base(node=node_row(found))
    if action == "select":
        return nodes_page(transport.nodes.select(
            capabilities=f["capabilities"], labels=f["labels"],
            stale_after=float(f["stale_after"] or 120.0)))
    if action == "pending":
        node_id = f["node"] or None
        objs = transport.tasks.list_live(node_id, limit=1000000)
        out = tasks_page(objs)
        out["pending_count"] = transport.pending_count(node_id)
        out["reply"] = format_mesh_query(out)
        return out
    if action == "live":
        return tasks_page(transport.tasks.list_live(
            f["node"] or None, limit=1000000))
    if action == "dead":
        return tasks_page(transport.dead_tasks(limit=1000000))
    if action == "orphans":
        return tasks_page(transport.tasks.orphan_tasks())
    if action == "progress":
        if transport.tasks.queue.get(f["job_id"]) is None:
            raise TaskNotFound(
                f"no task with job id {f['job_id']}")
        return base(job_id=f["job_id"],
                    progress=transport.tasks.progress(f["job_id"]))
    if action == "result":
        value = transport.result(f["job_id"])
        out = {"job_id": f["job_id"], "result": value}
        if local:
            job = transport.tasks.queue.get(f["job_id"])
            out["status"] = job.status if job else ""
            out["finished"] = out["status"] in (
                "done", "dead", "cancelled")
        return base(**out)
    if action == "stats":
        return base(stats=transport.stats(),
                    nodes=len(transport.all_nodes()),
                    active_nodes=len(transport.active_nodes()),
                    pending=transport.pending_count())
    if action == "register":
        existed = None
        if local and f["node"]:
            existed = transport.nodes.get(f["node"]) is not None
        node_obj = transport.register(
            f["name"] or "devon", platform=f["platform"],
            capabilities=f["capabilities"],
            node_id=f["node"] or None, labels=f["labels"])
        return base(node=node_row(node_obj), existed=existed,
                    transport="hub" if hub else "local")
    if action == "heartbeat":
        transport.heartbeat(f["node"], info=f["info"])
        return base(node=f["node"], heartbeat=True)
    if action == "deregister":
        removed = transport.nodes.deregister(f["node"])
        return base(node=node_row(removed), deregistered=True)
    if action == "labels":
        updated = transport.nodes.update_labels(
            f["node"], f["labels"])
        return base(node=node_row(updated))
    if action in _DISPATCH_ACTIONS:
        common = {
            "origin_node": f["origin_node"] or "devon",
            "target_node": f["target_node"] or None,
            "priority": 0 if f["priority"] is None else f["priority"],
            "delay": float(f["delay"] or 0.0),
            "max_attempts": (5 if f["max_attempts"] is None
                             else f["max_attempts"]),
            "expire_after": f["expire_after"],
            "target_capabilities": f["target_capabilities"],
            "target_labels": f["target_labels"]}
        if action == "dispatch":
            if local:
                job_id = transport.tasks.dispatch(
                    f["task_type"], f["payload"] or {},
                    dedupe_key=f["dedupe_key"] or None,
                    retry_policy=policy,
                    max_depth=f["max_depth"], **common)
            else:
                job_id = transport.dispatch(
                    f["task_type"], f["payload"] or {},
                    dedupe_key=f["dedupe_key"] or None, **common)
            return base(job_id=job_id, task_type=f["task_type"],
                        transport="hub" if hub else "local")
        if local:
            job_ids = transport.tasks.dispatch_many(
                f["task_type"], f["payloads"], **common)
        else:
            job_ids = []
            try:
                for item in f["payloads"]:
                    job_ids.append(transport.dispatch(
                        f["task_type"], item, **common))
            except Exception as exc:
                # Partial state named, never hidden: the jobs
                # already queued stay queued and are listed.
                raise MeshError(
                    f"dispatch_many queued {len(job_ids)} of "
                    f"{len(f['payloads'])} tasks before failing: "
                    f"{exc} (queued: {', '.join(job_ids)})"
                ) from exc
        rows = [{"job_id": j} for j in job_ids]
        page, paging = _ms_page(rows, limit, offset)
        return base(job_ids=page, task_type=f["task_type"],
                    **paging)
    if action == "poll":
        claimed = transport.poll(
            f["node"],
            batch=5 if f["batch"] is None else f["batch"],
            wait=float(f["wait"] or 0.0)) if not local else \
            _poll_local(transport, f)
        rows = [task_row(t) for t in claimed]
        page, paging = _ms_page(rows, limit, offset)
        return base(node=f["node"], tasks=page, **paging)
    if action == "task_heartbeat":
        alive = transport.task_heartbeat(
            f["job_id"], f["node"], detail=f["detail"])
        if not alive:
            if transport.tasks.queue.get(f["job_id"]) is None:
                raise TaskNotFound(
                    f"no task with job id {f['job_id']}")
            return _ms_err(
                "the task lease is lost — another worker may "
                "have picked it up", kind="refused",
                action=action)
        return base(job_id=f["job_id"], node=f["node"],
                    lease_alive=True)
    if action == "complete":
        if local:
            if transport.tasks.queue.get(f["job_id"]) is None:
                raise TaskNotFound(
                    f"no task with job id {f['job_id']}")
            landed = transport.complete(
                f["job_id"], result=f["result"],
                lease_token=f["lease_token"])
            if not landed:
                return _ms_err(
                    "the task did not complete — already "
                    "terminal or the lease token is stale",
                    kind="refused", action=action)
        else:
            transport.complete(
                f["job_id"], result=f["result"],
                lease_token=f["lease_token"])
        return base(job_id=f["job_id"], completed=True)
    if action == "fail":
        retry = True if f["retry"] is None else f["retry"]
        if local:
            verdict = transport.tasks.fail(
                f["job_id"], error=f["error"], retry=retry,
                lease_token=f["lease_token"])
            return base(job_id=f["job_id"], failed=True,
                        verdict=verdict)
        transport.fail(f["job_id"], error=f["error"], retry=retry,
                       lease_token=f["lease_token"])
        return base(job_id=f["job_id"], failed=True)
    if action == "cancel":
        if transport.tasks.queue.get(f["job_id"]) is None:
            raise TaskNotFound(
                f"no task with job id {f['job_id']}")
        if not transport.cancel(f["job_id"]):
            return _ms_err(
                "the task is already terminal — nothing to cancel",
                kind="refused", action=action)
        return base(job_id=f["job_id"], cancelled=True)
    if action == "wait":
        value = transport.wait_for_result(
            f["job_id"],
            timeout=30.0 if f["timeout"] is None
            else float(f["timeout"]))
        return base(job_id=f["job_id"], result=value,
                    finished=True)
    if action == "retry_dead":
        if transport.tasks.queue.get(f["job_id"]) is None:
            raise TaskNotFound(
                f"no task with job id {f['job_id']}")
        if not transport.retry_dead(f["job_id"]):
            return _ms_err(
                "the task is not in the dead-letter queue",
                kind="refused", action=action)
        return base(job_id=f["job_id"], replayed=True)
    if action == "prune":
        pruned = transport.nodes.prune(
            stale_after=float(f["stale_after"] or 1200.0))
        moved = None
        if f["retarget"]:
            try:
                moved = transport.tasks.retarget_orphans()
            except Exception as exc:
                return _ms_err(
                    f"pruned {pruned} node(s), then retargeting "
                    f"orphans failed: {exc}", kind="upstream",
                    action=action, pruned=pruned)
        return base(pruned=pruned, retargeted=moved)
    if action == "retarget":
        moved = transport.tasks.retarget_orphans(
            to_node=f["to_node"] or None)
        return base(retargeted=moved,
                    to_node=f["to_node"] or None)
    if action == "reclaim":
        return base(reclaimed=transport.tasks.reclaim())
    if action == "reap":
        return base(reaped=transport.tasks.reap_expired())
    return _ms_err("unknown mesh action", action=action)


def _poll_local(transport, f):
    if f["lease_seconds"] is None:
        return transport.poll(
            f["node"],
            batch=5 if f["batch"] is None else f["batch"],
            wait=float(f["wait"] or 0.0))
    # Lease-exact poll goes through the task layer; long-poll
    # wait composes by retrying until the deadline.
    import time
    deadline = time.monotonic() + float(f["wait"] or 0.0)
    while True:
        claimed = transport.tasks.poll(
            f["node"],
            batch=5 if f["batch"] is None else f["batch"],
            lease_seconds=float(f["lease_seconds"]))
        if claimed or time.monotonic() >= deadline:
            return claimed
        time.sleep(min(0.25, max(0.0, deadline - time.monotonic())))


def _shard_attach_action(action, f, *, peers, home, token, timeout,
                         limit, offset, base, scrub):
    """Ephemeral shard attach (the CLI composition verbs): probe,
    gossip and outbox heal, act, close without leaving."""
    from ..mesh import composition as comp

    composition = comp.attach_shard(
        f["node"] or None, peers=peers, home=home, token=token,
        timeout=float(timeout or 5.0))
    try:
        if action == "shard_attach":
            status = composition.status()
            status.pop("registry_path", None)
            if isinstance(status.get("peers"), dict):
                status["peers"] = {
                    k: _scrub_url(v)
                    for k, v in status["peers"].items()}
            return base(shard=status, ephemeral=True)
        if action == "shard_submit":
            receipt = composition.submit(
                f["key"], f["payload"] or {},
                owner_priority=bool(f["owner"]),
                force_owner=f["force_owner"])
            row = receipt.to_dict()
            if row.get("state") not in ("applied", "duplicate"):
                return _ms_err(
                    f"shard submit {row.get('state')}",
                    kind="refused", action=action, receipt=row)
            return base(receipt=row)
        if action == "shard_get":
            value = composition.get(f["key"])
            if value is None:
                return _ms_err(
                    f"no shard value for key {f['key']}",
                    kind="not_found", action=action)
            return base(key=f["key"], value=value)
        if action == "shard_ownership":
            rows = composition.ownership()
            page, paging = _ms_page(rows, limit, offset)
            return base(node_id=composition.node_id,
                        ownership=page, **paging)
        if action == "shard_membership":
            rows = composition.membership()
            page, paging = _ms_page(rows, limit, offset)
            return base(node_id=composition.node_id,
                        membership=page, **paging)
        if action == "shard_rebalance":
            force = None
            if f["force"]:
                force = {int(k): v for k, v in f["force"].items()}
            return base(rebalance=composition.rebalance(
                force=force))
        receipts = [r.to_dict() for r in composition.retry_outbox()]
        page, paging = _ms_page(receipts, limit, offset)
        return base(receipts=page,
                    pending_outbox=composition.box.pending_outbox(),
                    **paging)
    finally:
        composition.close(leave=False)


def format_mesh_query(out: dict[str, Any]) -> str:
    """Plain-words reply for chat/CLI surfaces."""
    if not isinstance(out, dict):
        return "mesh: no result"
    if not out.get("ok"):
        return f"mesh: {out.get('error') or 'failed'}"
    action = out.get("action", "")
    if action == "home":
        return f"mesh home: {out.get('home')} ({out.get('transport')})"
    if action == "actions":
        names = ", ".join(r["name"]
                          for r in out.get("catalogue", []))
        return (f"mesh actions ({out.get('count', 0)} of "
                f"{out.get('total', 0)}): {names}")
    if action == "errors":
        names = ", ".join(r["code"] for r in out.get("errors", []))
        return (f"mesh error codes ({out.get('count', 0)} of "
                f"{out.get('total', 0)}): {names}")
    if action == "status":
        if not out.get("db_present"):
            return "mesh: no database yet — no nodes, no tasks"
        return (f"mesh ({out.get('transport')}): "
                f"{out.get('active_nodes', 0)} active node(s), "
                f"{out.get('pending', 0)} pending task(s)")
    if action in ("nodes", "all_nodes", "suspect", "select"):
        if not out.get("nodes"):
            return "mesh: no nodes"
        return "mesh nodes:\n" + "\n".join(
            f"  {n.get('node_id')}: {n.get('name')} "
            f"({n.get('platform') or '?'}) — {n.get('presence')}"
            for n in out["nodes"])
    if action in ("node", "register", "labels", "deregister"):
        node = out.get("node") or {}
        verb = {"register": "registered", "deregister": "removed",
                "labels": "labels updated for"}.get(action, "node")
        return (f"mesh: {verb} {node.get('name')} "
                f"({node.get('node_id')}) — {node.get('presence')}")
    if action == "heartbeat":
        return f"mesh: heartbeat {out.get('node')} ok"
    if action == "dispatch":
        return (f"mesh: dispatched {out.get('task_type')} "
                f"(job {out.get('job_id')})")
    if action == "dispatch_many":
        return (f"mesh: dispatched {out.get('total', 0)} "
                f"{out.get('task_type')} task(s)")
    if action in ("poll", "pending", "live", "dead", "orphans"):
        if not out.get("tasks"):
            return f"mesh: no {action} tasks"
        return f"mesh {action} tasks:\n" + "\n".join(
            f"  {t.get('job_id')}: {t.get('task_type')} "
            f"→ {t.get('target_node') or 'any'}"
            for t in out["tasks"])
    if action == "complete":
        return f"mesh: completed {out.get('job_id')}"
    if action == "fail":
        return (f"mesh: failed {out.get('job_id')}"
                + (f" ({out['verdict']})" if out.get("verdict")
                   else ""))
    if action == "cancel":
        return f"mesh: cancelled {out.get('job_id')}"
    if action in ("result", "wait"):
        return f"mesh result {out.get('job_id')}: {out.get('result')}"
    if action == "prune":
        return f"mesh: pruned {out.get('pruned', 0)} stale node(s)"
    if action == "stats":
        return "mesh stats:\n" + json.dumps(
            out.get("stats", {}), indent=2, default=str)
    if action == "peers":
        if not out.get("peers"):
            return "mesh: no shard peers"
        return "mesh shard peers:\n" + "\n".join(
            f"  {p['node_id']} = {p['url']}" for p in out["peers"])
    if action == "shard_status":
        shard = out.get("shard") or {}
        return (f"mesh shard: {len(shard.get('peers', {}))} peer(s), "
                f"{shard.get('reachable', 0)} reachable")
    if action == "department":
        return "mesh department: " + str(
            (out.get("department") or {}).get("department", "mesh"))
    return "mesh: ok"


_LEGACY_ACTIONS = (
    "nodes", "register", "heartbeat", "dispatch", "poll",
    "complete", "fail", "pending", "prune", "stats")
_LEGACY_PARAMS = {
    "name", "platform", "capabilities", "labels", "node_id",
    "node", "task_type", "payload", "origin_node", "target_node",
    "priority", "dedupe_key", "delay", "max_attempts",
    "expire_after", "target_capabilities", "target_labels",
    "batch", "job_id", "result", "error", "retry", "limit",
    "stale_after", "hub_url", "token", "info"}


def mesh(action: str = "nodes", **kwargs: Any) -> dict[str, Any]:
    """The mesh family, as a plain function (sync — the organ is
    sync). Legacy shape over ``mesh_query``."""
    if action is not None and not isinstance(action, str):
        raise ValueError("mesh action must be a string")
    verb = str(action or "nodes").strip().lower().replace("-", "_")
    if verb not in _LEGACY_ACTIONS:
        raise ValueError(f"unknown mesh action {verb!r}; "
                         f"use one of {', '.join(_LEGACY_ACTIONS)}")
    params = kwargs.get("params")
    if params is not None and not isinstance(params, dict):
        raise ValueError("mesh params must be a mapping")
    params = dict(params or {})
    unknown = sorted(set(params) - _LEGACY_PARAMS)
    if unknown:
        raise ValueError(
            f"unknown mesh param(s): {', '.join(unknown)}")
    node = kwargs.get("node") or ""
    if not isinstance(node, str):
        raise ValueError("mesh node must be a string")
    hub_url = kwargs.get("hub_url") or params.pop("hub_url", "") or ""
    token = kwargs.get("token") or params.pop("token", "") or ""
    query_kwargs: dict[str, Any] = {
        "limit": 1000, "context": kwargs.get("context"),
        "hub_url": hub_url, "token": token}
    if verb == "nodes":
        pass
    elif verb == "register":
        query_kwargs.update(
            name=node or params.get("name") or "devon",
            node=params.get("node_id") or "",
            platform=params.get("platform") or "",
            capabilities=params.get("capabilities"),
            labels=params.get("labels"))
    elif verb == "heartbeat":
        query_kwargs.update(
            node=node or params.get("node_id") or "",
            info=params.get("info"))
    elif verb == "dispatch":
        query_kwargs.update(
            task_type=params.get("task_type")
            or kwargs.get("task_type") or "",
            payload=params.get("payload"),
            origin_node=params.get("origin_node") or "",
            target_node=params.get("target_node") or "",
            priority=params.get("priority"),
            dedupe_key=params.get("dedupe_key") or "",
            delay=params.get("delay"),
            max_attempts=params.get("max_attempts"),
            expire_after=params.get("expire_after"),
            target_capabilities=params.get("target_capabilities"),
            target_labels=params.get("target_labels"))
    elif verb == "poll":
        query_kwargs.update(
            node=node or params.get("node_id") or "",
            batch=params.get("batch"))
    elif verb == "complete":
        query_kwargs.update(
            job_id=params.get("job_id") or kwargs.get("job_id") or "",
            result=params.get("result"))
    elif verb == "fail":
        query_kwargs.update(
            job_id=params.get("job_id") or kwargs.get("job_id") or "",
            error=params.get("error") or "",
            retry=params.get("retry"))
    elif verb == "pending":
        query_kwargs.update(
            node=params.get("node") or node or "",
            limit=params.get("limit") or 1000)
    elif verb == "prune":
        query_kwargs.update(stale_after=params.get("stale_after"))
    leftover = set(params) - {
        "register": {"name", "platform", "capabilities", "labels",
                     "node_id"},
        "heartbeat": {"node_id", "info"},
        "dispatch": {"task_type", "payload", "origin_node",
                     "target_node", "priority", "dedupe_key",
                     "delay", "max_attempts", "expire_after",
                     "target_capabilities", "target_labels"},
        "poll": {"node_id", "batch"},
        "complete": {"job_id", "result"},
        "fail": {"job_id", "error", "retry"},
        "pending": {"node", "limit"},
        "prune": {"stale_after"},
    }.get(verb, set())
    if leftover:
        raise ValueError(
            f"mesh param(s) {', '.join(sorted(leftover))} "
            f"do not belong to {verb}")
    out = mesh_query(verb, **query_kwargs)
    if not out.get("ok"):
        return {"ok": False, "error": out.get("error"),
                "error_kind": out.get("error_kind"),
                "kind": out.get("mesh_code") or out.get("error_kind")}
    if verb == "nodes":
        return {"ok": True, "nodes": out["nodes"],
                "count": out["total"]}
    if verb == "register":
        return {"ok": True, "node": out["node"]}
    if verb == "heartbeat":
        return {"ok": True, "node": out["node"],
                "heartbeat": True}
    if verb == "dispatch":
        return {"ok": True, "job_id": out["job_id"]}
    if verb in ("poll", "pending"):
        return {"ok": True, "node": out.get("node", node),
                "tasks": out["tasks"], "count": out["total"]}
    if verb == "complete":
        return {"ok": True, "job_id": out["job_id"],
                "completed": True}
    if verb == "fail":
        return {"ok": True, "job_id": out["job_id"],
                "failed": True}
    if verb == "prune":
        return {"ok": True, "pruned": out["pruned"]}
    return {"ok": True, "stats": out["stats"]}


def mesh_sync(action: str = "nodes", **kwargs: Any) -> dict[str, Any]:
    """Sync entry — the registry, the chat handler and the CLI
    call this."""
    try:
        return mesh(action, **kwargs)
    except Exception as exc:  # noqa: BLE001 - chat replies, never traces
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def register(registry: Any) -> None:
    """Attach the mesh family to a registry."""
    @registry.register(
        "mesh",
        description=(
            "The device mesh — phone/cloud node presence and the "
            "durable leased task queue. Actions: nodes=<presence "
            "table>; register=<register this node, params=<{platform, "
            "capabilities, labels}>>; heartbeat=<heartbeat a node, "
            "node=<node-id>>; dispatch=<queue a task, params="
            "<{task_type, payload, target_node, priority, "
            "dedupe_key, delay, max_attempts, expire_after, "
            "target_capabilities, target_labels}>>; poll=<claim "
            "tasks for a node, node=<node-id>, params=<{batch}>>; "
            "complete=<finish a task, params=<{job_id, result}>>; "
            "fail=<fail a task, params=<{job_id, error, retry}>>; "
            "pending=<queued tasks, params=<{node}>>; prune=<drop "
            "stale nodes>; stats=<transport stats>. Local database "
            "by default; hub_url (or NM_HUB_URL) talks to a remote "
            "hub, labels and dedupe honoured there too. (The /mesh "
            "chat command and `nm mesh` CLI drive the same mesh.)"
        ),
        capability=Capability.SYS_CONFIG,
    )
    def mesh_tool(action: str = "nodes", node: str = "",
                  hub_url: str = "", params: dict | None = None,
                  task_type: str = "", job_id: str = "",
                  token: str = "") -> dict[str, Any]:
        return mesh_sync(action, node=node, hub_url=hub_url,
                         params=params, task_type=task_type,
                         job_id=job_id, token=token)
