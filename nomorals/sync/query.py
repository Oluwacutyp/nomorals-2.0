"""Sync parity query: one validated composition for every surface.

Delegates to the sync department (specialists, pipeline, metrics,
learning, QA), the surface ops (run/preview/history/gc/digest/
peer/namespace verbs over the HLC store + replication engine)
and the store itself (records, tombstones, digest). Catalog
reads (status/home/actions/help/specialists/capabilities)
create nothing and carry counts/names only. Record values,
namespace values, peer locations and every write are POST-only
at the endpoint and fail closed without tenant_id + owner_id:
replicated state is the owner's, so it never rides a query
string and never leaves unscoped. The existing ``/sync`` chat
verb and ``nm sync`` CLI keep their shapes and delegate to the
same organ; no registered command/tool census moves here.

The store is pre-read read-only: a corrupt database is named
unavailable and never emptied, a symlinked home/database/
peer-db is refused, and reads over a missing store run in
memory so they create nothing on disk. Blank NM_HOME never
means the working directory. Validation runs before any store
or network touch; no path, hub url, device id or supplied
tenant/owner id is echoed. No peer configured is named
unavailable with its remedy, never a fabricated sync. No moral
filtering, no artificial limits: workers=0 is unlimited,
capability identical across profiles with only lane width
adapting.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "list", "show", "namespaces",
         "namespace", "conflicts", "history", "digest", "peer",
         "preview", "metrics", "learning", "health", "qa",
         "audit")
WRITES = ("put", "put_many", "delete", "run", "push", "pull",
          "gc", "ns_create", "ns_put", "ns_append", "ns_incr",
          "ns_resolve", "ns_delete", "ns_merge", "command")
SYNC_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities")
_ALIASES = {"keys": "list", "get": "show", "doctor": "qa",
            "both": "run", "sync": "run", "ns_list": "namespaces",
            "ns_get": "namespace", "ns_conflicts": "conflicts"}
_FIELDS = {"text", "args", "key", "value", "records", "name",
           "kind", "amount", "item_id", "direction", "peer_db",
           "hub_url", "hub", "publish", "apply", "ping",
           "workers", "tenant_id", "owner_id", "actor_id",
           "limit", "offset", "root"}
_STR = {"text", "args", "key", "name", "kind", "item_id",
        "direction", "peer_db", "hub_url", "tenant_id",
        "owner_id", "actor_id", "root"}
_SCOPED = {"list", "show", "namespaces", "namespace",
           "conflicts", "history", "digest", "peer", "preview",
           "metrics", "learning", "health", "qa",
           "audit"} | set(WRITES)
_HELP = ("Sync: HLC-ordered multi-device replication with "
         "per-field merge and visible namespace conflicts. "
         "'sync status' counts, 'sync list' the keys, "
         "'/sync push' / '/sync pull' move records, "
         "'/sync ns list' the typed namespaces.")


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower().replace("-", "_")
    return _ALIASES.get(act, act)


def sync_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "sync", "error_kind": kind,
            "error": message, "provenance": "sync organ", **extra}


def _page(items: list, limit: int, offset: int) -> dict[str, Any]:
    return {"items": items[offset:offset + limit],
            "total": len(items), "limit": limit, "offset": offset,
            "has_more": offset + limit < len(items)}


def _home(context: Any, root: Any) -> Path | dict[str, Any]:
    if root is not None:
        if not isinstance(root, (str, os.PathLike)):
            return _err("bad_input", "root must be a path string")
        if not str(root).strip():
            return _err("bad_input", "root must not be blank")
        return Path(str(root).strip()).expanduser()
    settings = getattr(context, "settings", None) if context else None
    hp = getattr(settings, "home_path", None) if settings else None
    if hp is not None and not isinstance(hp, (str, os.PathLike)):
        return _err("bad_input", "home_path must be a path string")
    raw = str(hp).strip() if hp and str(hp).strip() else (
        (os.environ.get("NM_HOME") or "").strip()
        or (os.environ.get("NOMORALS_HOME") or "").strip()
        or "~/.nomorals")
    return Path(raw).expanduser()


def _probe(db_path: Path) -> str:
    """missing|empty|ready|corrupt — read-only, creates nothing."""
    if not db_path.is_file():
        return "missing"
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            row = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name='sync_records'").fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return "corrupt"
    return "ready" if row else "empty"


def _session(context: Any, home: Path, *, write: bool,
             root_given: bool):
    """(session, error) — live context db wins unless root given."""
    from .config import SyncConfig
    from .engine import SyncEngine
    from .store import SyncStore
    from .surface import SyncSession, build_session
    if not root_given and context is not None and (
            getattr(context, "db", None) is not None
            or getattr(context, "_sync_peer", None) is not None
            or getattr(context, "_sync_peer_store", None) is not None):
        return build_session(context), None
    db_path = home / "nomorals.db"
    for candidate in (home, db_path):
        if candidate.is_symlink():
            return None, _err("refused",
                              "sync store must not be a symlink")
    state = _probe(db_path)
    if state == "corrupt":
        return None, _err(
            "unavailable",
            "sync store is damaged; refusing to empty it")
    from ..storage.db import Database
    cfg = SyncConfig.from_env()
    device_id = cfg.device_id or str(
        getattr(context, "device_id", "") or "").strip() or "devon"
    if state in ("missing", "empty") and not write:
        db = Database(":memory:")
    else:
        if write and state == "missing":
            try:
                home.mkdir(parents=True, exist_ok=True)
            except OSError:
                return None, _err("unavailable",
                                  "sync home is unwritable")
            if db_path.is_symlink() or home.is_symlink():
                return None, _err(
                    "refused", "sync store must not be a symlink")
        db = Database(str(db_path))
    store = SyncStore(db, device_id=device_id)
    engine = SyncEngine(
        db, store, retry_attempts=cfg.retries,
        retry_base_s=cfg.retry_base_s,
        retry_max_s=max(cfg.retry_base_s, cfg.retry_max_s))
    # Keep injected peers reachable even on the root path.
    return SyncSession(context=context, cfg=cfg, db=db,
                       store=store, engine=engine,
                       device_id=device_id), None


def _peer_problem(peer_db: str) -> dict[str, Any] | None:
    if not peer_db:
        return None
    path = Path(peer_db).expanduser()
    if path.is_symlink():
        return _err("refused", "peer store must not be a symlink")
    if _probe(path) == "corrupt":
        return _err("unavailable",
                    "peer store is damaged; refusing to empty it")
    return None


def _record_view(record: Any, *, value: bool) -> dict[str, Any]:
    out = {"key": record.key, "deleted": bool(record.deleted),
           "seq": getattr(record, "seq", None),
           "updated_at": record.updated_at,
           "fields": sorted(record.value or {})}
    if value:
        out["value"] = record.value
    return out


def _op_error(out: dict[str, Any]) -> dict[str, Any]:
    """Map a surface-op failure to an honest, echo-free error."""
    if out.get("status") == "not_configured" or \
            out.get("config_missing"):
        return _err("unavailable",
                    "no sync peer configured — set NM_HUB_URL "
                    "(device hub), or pass peer_db / hub_url")
    return _err("upstream", "sync operation failed")


def sync_query(action: Any = "status", *, context: Any = None,
               **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in SYNC_QUERY_ACTIONS:
        return _err("bad_input", "unknown sync action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input",
                    f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    for key in ("hub", "publish", "apply", "ping"):
        if kw.get(key) is not None and not isinstance(kw[key], bool):
            return _err("bad_input", f"{key} must be a boolean")
    for key in ("limit", "offset", "workers", "amount"):
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    records = kw.get("records")
    if records is not None and (
            not isinstance(records, dict)
            or any(not isinstance(k, str) or not k.strip()
                   or not isinstance(v, dict)
                   for k, v in records.items())):
        return _err("bad_input",
                    "records must be an object of objects")
    limit = kw.pop("limit", 20)
    offset = kw.pop("offset", 0)
    limit = 20 if limit is None else limit
    offset = 0 if offset is None else offset
    if limit < 1:
        return _err("bad_input", "limit must be at least 1")
    if offset < 0:
        return _err("bad_input", "offset must be at least 0")
    workers = kw.pop("workers", None)
    if workers is not None and workers < 0:
        return _err("bad_input", "workers must be at least 0")
    # workers=0 is unlimited, kept (owner call).
    amount = kw.pop("amount", None)

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    key, name = s("key"), s("name")
    kind = s("kind").lower() or "map"
    item_id = s("item_id")
    direction = s("direction").lower()
    peer_db, hub_url = s("peer_db"), s("hub_url")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    value = kw.pop("value", None)
    records = kw.pop("records", None)
    hub = bool(kw.pop("hub", None))
    publish = kw.pop("publish", None)
    apply_ = kw.pop("apply", None)
    ping = kw.pop("ping", None)
    root = kw.pop("root", None)

    if act == "command":
        lowered = text.strip()
        for prefix in ("/sync ", "sync "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower(), rest.strip()
        mapping = {"status": "status", "help": "help",
                   "keys": "list", "list": "list",
                   "history": "history", "digest": "digest",
                   "preview": "preview", "peer": "peer",
                   "push": "push", "pull": "pull", "both": "run",
                   "health": "health", "qa": "qa",
                   "doctor": "qa", "actions": "actions",
                   "specialists": "specialists"}
        if verb in mapping and not rest:
            act = mapping[verb]
        elif verb == "ns" and rest in ("list", "conflicts"):
            act = "namespaces" if rest == "list" else "conflicts"
        elif verb in ("get", "show", "delete") and rest:
            act = "show" if verb in ("get", "show") else "delete"
            key = rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a sync command")

    # Validate everything before touching any store or network.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label, val in (("tenant_id", tenant_id),
                       ("owner_id", owner_id)):
        if val and (len(val) > 256 or any(
                c in val for c in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    if direction and direction not in ("push", "pull", "both"):
        return _err("bad_input", "direction is not valid")
    if act in ("push", "pull"):
        direction = act
        act = "run"
    direction = direction or "both"
    if kind not in ("map", "list", "counter"):
        return _err("bad_input", "kind is not valid")
    if hub_url and not hub_url.lower().startswith(
            ("http://", "https://")):
        return _err("bad_input", "hub_url must be http(s)")
    if act in ("show", "delete") and not key:
        return _err("bad_input", f"{act} needs key")
    if act == "put" and (not key or not isinstance(value, dict)):
        return _err("bad_input", "put needs key and object value")
    if act == "put_many" and not records:
        return _err("bad_input", "put_many needs records")
    if act in ("namespace", "ns_create", "ns_put", "ns_append",
               "ns_incr", "ns_resolve", "ns_delete") and not name:
        return _err("bad_input", f"{act} needs name")
    if act in ("ns_put", "ns_resolve") and not key:
        return _err("bad_input", f"{act} needs key")
    problem = _peer_problem(peer_db)
    if problem:
        return problem
    if peer_db and act in ("preview", "digest", "peer") and not \
            Path(peer_db).expanduser().is_file():
        # A read never creates the peer store it was asked about.
        return _err("unavailable", "peer store is unavailable")

    home = _home(context, root)
    if isinstance(home, dict):
        return home
    base = {"ok": True, "department": "sync", "action": act,
            "provenance": "sync organ"}
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in SYNC_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["/sync status", "sync list",
                             "python -m nomorals.sync status"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act == "specialists":
        from .department import SPECIALISTS
        items = [{"specialist": k, **v}
                 for k, v in SPECIALISTS.items()]
        return {**base, **_page(items, limit, offset)}
    if act == "capabilities":
        from .department import PIPELINE, SPECIALISTS
        items = [{"stage": stage["name"],
                  "responsibility": stage["responsibility"]}
                 for stage in PIPELINE]
        return {**base, **_page(items, limit, offset),
                "specialists": len(SPECIALISTS)}
    if act == "metrics":
        from .department import metrics
        report = metrics()
        actions = report.get("actions") or {}
        return {**base, "metrics": {
            "actions": sorted(actions) if isinstance(actions, dict)
            else [],
            "calls": int(report.get("calls") or 0),
            "failures": int(report.get("failures") or 0),
            "denied": int(report.get("denied") or 0)}}
    if act == "learning":
        from .department import learning_stats
        stats = learning_stats()
        return {**base, "learning": {
            "shared_available": bool(stats.get("shared_available")),
            "evolution_targets": len(
                stats.get("evolution_targets") or [])}}
    if act == "qa":
        from .department import qa_self_check
        verdict = qa_self_check()
        checks = verdict.get("checks") or []
        return {**base, "qa": {
            "ok": bool(verdict.get("ok")), "checks": len(checks),
            "failed": [c.get("check") for c in checks
                       if not c.get("ok")]}}
    if act == "audit":
        from .department import audit_trail
        rows = audit_trail(limit + offset)
        items = [{k: row.get(k) for k in
                  ("action", "success", "label", "at", "ts")
                  if k in row} for row in rows]
        return {**base, **_page(items, limit, offset)}

    session, problem = _session(
        context, home, write=act in WRITES,
        root_given=root is not None)
    if problem:
        return problem
    store = session.store
    try:
        if act in ("status", "home"):
            from .department import SPECIALISTS
            from .ns_store import load_set
            nset = load_set(store, session.device_id)
            return {**base, "stats": {
                "keys": store.count(),
                "tombstones": store.tombstone_count(),
                "namespaces": len(nset.names()),
                "open_conflicts": sum(
                    len(nset.get(n).open_conflicts())
                    for n in nset.names() if nset.get(n)),
                "specialists": len(SPECIALISTS),
                "mode": session.cfg.mode,
                "profile": "capability identical across profiles; "
                           "only lane width adapts; "
                           "workers=0 unlimited",
                "verification": "catalog counts only; live peer "
                                "sync is not claimed here"}}
        if act == "health":
            return {**base, "health": {
                "ok": True, "keys": store.count(),
                "tombstones": store.tombstone_count()}}
        if act == "list":
            items = []
            for record_key in store.keys():
                record = store.get(record_key)
                if record is not None:
                    items.append(_record_view(record, value=False))
            return {**base, **_page(items, limit, offset)}
        if act == "show":
            record = store.get(key)
            if record is None:
                return _err("not_found", "no such key")
            return {**base, "record": _record_view(record,
                                                   value=True)}
        if act == "put":
            record = store.put(key, value)
            return {**base, "record": _record_view(record,
                                                   value=True),
                    "reply": f"Stored {key} for sync."}
        if act == "put_many":
            written = store.put_many(records)
            items = [_record_view(r, value=False) for r in written]
            return {**base, **_page(items, limit, offset),
                    "reply": f"Stored {len(written)} record(s) "
                             "for sync."}
        if act == "delete":
            if store.get(key) is None:
                return _err("not_found", "no such key")
            record = store.delete(key)
            return {**base, "deleted": True, "key": key,
                    "seq": getattr(record, "seq", None),
                    "reply": f"Deleted {key}; the tombstone "
                             "replicates on next push."}
        if act in ("namespaces", "namespace", "conflicts",
                   "ns_create", "ns_put", "ns_append", "ns_incr",
                   "ns_resolve", "ns_delete", "ns_merge"):
            from .surface import ns_op
            sub = {"namespaces": "list", "namespace": "get",
                   "conflicts": "conflicts",
                   "ns_create": "create", "ns_put": "put",
                   "ns_append": "append", "ns_incr": "incr",
                   "ns_resolve": "resolve",
                   "ns_delete": "delete",
                   "ns_merge": "merge"}[act]
            out = ns_op(session, sub, name=name, key=key,
                        value=value, kind=kind,
                        amount=1 if amount is None else amount,
                        item_id=item_id, peer_db=peer_db,
                        hub_url=hub_url, hub=hub)
            if not out.get("ok"):
                if out.get("status") == "not_configured":
                    return _op_error(out)
                message = str(out.get("error") or "")
                if "no such namespace" in message:
                    return _err("not_found", "no such namespace")
                return _err("bad_input",
                            "namespace operation is not valid")
            out.pop("peer_id", None)
            if act == "namespaces":
                items = [{"name": row["name"], "kind": row["kind"],
                          "open_conflicts":
                              row["open_conflicts"]}
                         for row in out.get("namespaces", [])]
                return {**base, **_page(items, limit, offset)}
            if act == "conflicts":
                rows = out.get("conflicts") or []
                return {**base, **_page(rows, limit, offset),
                        "count": out.get("count", len(rows))}
            return {**base, **{k: v for k, v in out.items()
                               if k != "ok"},
                    "reply": f"Namespace {name or 'merge'}: "
                             f"{sub} done."}
        if act == "history":
            from .surface import history_op
            # Same peer identity the run recorded under; the
            # location itself never leaves in the result.
            peer_id = peer_db or ("hub" if (hub_url or hub)
                                  else None)
            out = history_op(session, limit=limit + offset,
                             peer_id=peer_id)
            rows = out.get("history") or []
            items = [{k: row.get(k) for k in
                      ("id", "started_at", "finished_at", "ok",
                       "pushed", "pulled", "conflicts_resolved",
                       "direction") if k in row} for row in rows]
            return {**base, **_page(items, limit, offset)}
        if act == "digest":
            from .surface import digest_op
            out = digest_op(session, peer_db=peer_db,
                            hub_url=hub_url, hub=hub)
            result = {**base, "digest": out.get("digest"),
                      "keys": out.get("keys")}
            if "converged" in out:
                result["converged"] = out["converged"]
                diff = out.get("diff") or {}
                result["diff"] = {
                    k: len(v) if isinstance(v, list) else v
                    for k, v in diff.items()}
            elif peer_db or hub_url or hub:
                return _err("unavailable",
                            "peer digest is unavailable")
            return result
        if act == "peer":
            from .surface import peer_info_op
            out = peer_info_op(session, peer_db=peer_db,
                               hub_url=hub_url, hub=hub,
                               ping=bool(ping))
            if not out.get("ok"):
                return _op_error(out)
            return {**base, "peer": {
                "kind": out.get("kind"),
                "ping": out.get("ping")}}
        if act == "preview":
            from .surface import preview_op
            out = preview_op(session, direction,
                             peer_db=peer_db, hub_url=hub_url,
                             hub=hub)
            if not out.get("ok"):
                return _op_error(out)
            preview = out.get("preview") or {}
            return {**base, "preview": {
                k: preview.get(k) for k in
                ("direction", "push_total", "pull_total",
                 "conflicts") if k in preview}}
        if act == "gc":
            from .surface import gc_op
            out = gc_op(session, apply=bool(apply_))
            return {**base, "gc": {
                k: out.get(k) for k in
                ("candidates", "removed", "kept", "grace_days",
                 "applied") if k in out},
                "reply": "Tombstone GC evaluated."}
        if act == "run":
            from .surface import run_sync
            out = run_sync(
                session, direction, peer_db=peer_db,
                hub_url=hub_url, hub=hub,
                publish=True if publish is None else publish,
                apply=True if apply_ is None else apply_)
            if not out.get("ok"):
                return _op_error(out)
            result = out.get("result") or {}
            return {**base, "direction": direction,
                    "result": {k: result.get(k) for k in
                               ("ok", "pushed", "pulled",
                                "conflicts_resolved", "errors")
                               if k in result},
                    "open_conflicts":
                        (out.get("open_conflicts") or {}).get(
                            "count", 0),
                    "reply": f"Sync {direction} done."}
    except OSError:
        return _err("unavailable", "sync store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"sync organ failed ({type(exc).__name__})")
    return _err("bad_input", "unknown sync action")


def format_sync_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Sync: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Sync {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("key") or item.get("name")
                         or item.get("specialist")
                         or item.get("stage")
                         or item.get("action") or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Sync: {stats['keys']} key(s), "
                f"{stats['namespaces']} namespace(s), "
                f"{stats['open_conflicts']} open conflict(s)")
    return f"Sync {act}: ok"


__all__ = ["GET_READS", "READS", "SYNC_QUERY_ACTIONS", "WRITES",
           "format_sync_query", "sync_is_write", "sync_query"]
