"""Offline: the offline-fallback substrate, as a brain tool.

A thin surface over :mod:`nomorals.offline` and
:mod:`nomorals.agents.offline_host` — the organ owns the persisted
action queue, the FIFO sync with conflict flagging, and the
degraded-capability matrix; the tool only routes arguments and shapes
the reply. The package is inert while online by design: ``status``
reads the durable state (queue rows, the 5-minute sync job, the
BrainGate episodes, the matrix) and says plainly that it cannot see
whether this process is offline *right now* — connectivity is
observed in memory by the live runtime, a durable read sees only the
aftermath.

Actions: status=<queue + sync job + BrainGate + matrix>;
queue=<the queued actions, identity only — never payloads>;
matrix=<the degraded-capability matrix>; sync=<drain the queue now
through the sync engine (the same drain the 5-minute tick runs)>.
"""

from __future__ import annotations

from typing import Any

from ..agents.offline_host import OfflineHost, summarize_offline_state
from ..core.policy import Capability
from ..offline import OfflineQueue, matrix_table

__all__ = ["register", "offline", "offline_sync", "offline_query",
           "format_offline_query", "OFFLINE_QUERY_ACTIONS"]

_ACTIONS = ("status", "queue", "matrix", "sync")


def _params(params: dict | None) -> dict:
    return dict(params or {})


def offline(action: str = "status", **kwargs: Any) -> dict[str, Any]:
    """The offline family, as a plain function (sync)."""
    action = (action or "status").lower()
    if action not in _ACTIONS:
        raise ValueError(f"unknown offline action {action!r}; "
                         f"use one of {', '.join(_ACTIONS)}")
    args = _params(kwargs.get("params"))
    queue = OfflineQueue()
    if action == "status":
        summary = summarize_offline_state(queue=queue)
        summary["ok"] = True
        summary["live_connectivity"] = (
            "unknown from here — connectivity is observed in memory "
            "by the live runtime; a non-empty queue means a send "
            "failed and the action is still waiting")
        return summary
    if action == "queue":
        summary = summarize_offline_state(queue=queue)
        return {"ok": True, "rows": summary["queue"]["rows"],
                "pending": summary["queue"]["pending"],
                "failed": summary["queue"]["failed"],
                "synced": summary["queue"]["synced"],
                "total": summary["queue"]["total"]}
    if action == "matrix":
        return {"ok": True, "matrix": matrix_table()}
    # sync: drain now through the host (same drain the tick runs).
    host = OfflineHost(queue=queue)
    result = host.drain()
    result["ok"] = bool(result.get("ok", True))
    return result


def offline_sync(action: str = "status", **kwargs: Any) -> dict[str, Any]:
    """Sync entry — the registry, the chat handler and the CLI call this."""
    try:
        return offline(action, **kwargs)
    except Exception as exc:  # noqa: BLE001 - chat replies, never traces
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def register(registry: Any) -> None:
    """Attach the offline family to a registry."""
    @registry.register(
        "offline",
        description=(
            "The offline fallback — persisted action queue, FIFO "
            "sync with conflict flagging, degraded-capability "
            "matrix. Actions: status=<queue + sync job + BrainGate "
            "+ matrix>; queue=<the queued actions, identity only>; "
            "matrix=<the degraded-capability matrix>; sync=<drain "
            "the queue now, the same drain the 5-minute tick runs>. "
            "Inert while online by design; status says plainly it "
            "cannot see live connectivity from a durable read. (The "
            "/offline chat command and `nm offline` CLI drive the "
            "same state.)"
        ),
        capability=Capability.SYS_CONFIG,
    )
    def offline_tool(action: str = "status",
                     params: dict | None = None) -> dict[str, Any]:
        return offline_sync(action, params=params)


# --- Wave 144: composed parity query ---
OFFLINE_QUERY_ACTIONS = ("status", "home", "actions", "queue",
                         "matrix", "explain", "sync")
_OQ_WRITES = ("sync",)
_OQ_LEVELS = ("full", "degraded", "unavailable")
_OQ_QSTATUSES = ("pending", "failed", "conflict", "synced")
_OQ_SOURCE = ("offline organ exactly (nomorals.tools.offline over "
              "nomorals.offline queue/matrix + agents.offline_host); "
              "durable state only, live connectivity named unknown, "
              "queue rows identity-only never payloads")
_OQ_CATALOGUE = (
    {"name": "status", "action": "status",
     "does": "queue + sync job + BrainGate + matrix summary"},
    {"name": "queue", "action": "queue",
     "does": "queued actions paged, identity only, filter by status"},
    {"name": "matrix", "action": "matrix",
     "does": "degraded-capability matrix paged, filter by level"},
    {"name": "explain", "action": "explain",
     "does": "one feature's offline level and whether it may run"},
    {"name": "sync", "action": "sync",
     "does": "drain the queue now, same drain as the tick (POST)"},
)


def _oq_err(msg, kind="bad_input", action="", **extra):
    return {"ok": False, "action": action, "error": msg,
            "error_kind": kind, "source": _OQ_SOURCE, **extra}


def _oq_page(rows, limit, offset):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def offline_query(action="status", *, limit=20, offset=0, level="",
                  status="", feature="", organ=None, explainer=None):
    """Composed surface over the offline organ exactly; validation
    before any queue/matrix touch, no second queue. Sync drains the
    real queue, so the endpoint keeps it POST-only."""
    action = str(action or "status").strip().lower()
    if action not in OFFLINE_QUERY_ACTIONS:
        return _oq_err(
            f"unknown offline action {action!r} — one of "
            f"{', '.join(OFFLINE_QUERY_ACTIONS)}", action=action)
    for n, v in (("limit", limit), ("offset", offset)):
        if isinstance(v, bool) or not isinstance(v, int):
            return _oq_err(f"{n} must be an integer", action=action)
    if limit < 1 or offset < 0:
        return _oq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    for n, v in (("level", level), ("status", status),
                 ("feature", feature)):
        if not isinstance(v, str):
            return _oq_err(f"{n} must be a string", action=action)
    level, status = level.strip().lower(), status.strip().lower()
    if level and level not in _OQ_LEVELS:
        return _oq_err(f"level must be one of {', '.join(_OQ_LEVELS)}",
                       action=action)
    if status and status not in _OQ_QSTATUSES:
        return _oq_err(
            f"status must be one of {', '.join(_OQ_QSTATUSES)}",
            action=action)
    if action == "explain" and not feature.strip():
        return _oq_err("explain needs a feature", action=action)
    for n, v in (("organ", organ), ("explainer", explainer)):
        if v is not None and not callable(v):
            return _oq_err(f"{n} must be callable", action=action)

    run = organ or offline
    base = {"ok": True, "action": action,
            "actions": list(OFFLINE_QUERY_ACTIONS),
            "source": _OQ_SOURCE, "write": action in _OQ_WRITES}
    try:
        if action in ("home", "actions"):
            page, meta = _oq_page(
                [dict(s) for s in _OQ_CATALOGUE], limit, offset)
            return {**base, "catalogue": page, **meta,
                    "levels": list(_OQ_LEVELS),
                    "note": "inert while online by design; status "
                            "cannot see live connectivity"}
        if action == "explain":
            if explainer is not None:
                out = explainer(feature.strip())
            else:
                from ..offline.matrix import explain
                out = explain(feature.strip())
            if not out.get("known"):
                return _oq_err(
                    f"unknown offline feature {feature.strip()!r} — "
                    f"unlisted features claim nothing offline",
                    kind="not_found", action=action, explain=out)
            return {**base, "explain": out}
        if action == "status":
            out = run("status")
            if not out.get("ok"):
                return _oq_err(str(out.get("error") or "offline failed"),
                               kind="upstream", action=action)
            matrix = list(out.get("matrix") or [])
            page, meta = _oq_page(matrix, limit, offset)
            return {**base,
                    **{k: v for k, v in out.items()
                       if k not in ("ok", "matrix")},
                    "matrix": page, **meta}
        if action == "queue":
            out = run("queue")
            if not out.get("ok"):
                return _oq_err(str(out.get("error") or "offline failed"),
                               kind="upstream", action=action)
            rows = list(out.get("rows") or [])
            if status:
                rows = [r for r in rows
                        if str(r.get("status") or "") == status]
            page, meta = _oq_page(rows, limit, offset)
            return {**base, "rows": page,
                    **{k: out.get(k) for k in
                       ("pending", "failed", "synced")},
                    **meta}
        if action == "matrix":
            out = run("matrix")
            if not out.get("ok"):
                return _oq_err(str(out.get("error") or "offline failed"),
                               kind="upstream", action=action)
            rows = list(out.get("matrix") or [])
            if level:
                rows = [r for r in rows
                        if str(r.get("level") or "") == level]
            page, meta = _oq_page(rows, limit, offset)
            return {**base, "matrix": page, "levels": list(_OQ_LEVELS),
                    **meta}
        out = run("sync")  # sync
        if not out.get("ok"):
            return _oq_err(str(out.get("error") or "sync failed"),
                           kind="upstream", action=action,
                           result=out)
        return {**base, "result": out}
    except ValueError as exc:
        return _oq_err(str(exc), action=action)
    except Exception as exc:  # noqa: BLE001 - honest upstream
        return _oq_err(f"{type(exc).__name__}: {exc}",
                       kind="upstream", action=action)


def format_offline_query(out):
    if not out.get("ok"):
        return f"Offline: {out.get('error', 'failed')}"
    a = out.get("action")
    if a in ("home", "actions"):
        return "\n".join(f"{s['name']} — {s['does']}"
                         for s in out["catalogue"])
    if a == "status":
        q = out.get("queue") or {}
        return (f"Offline queue: {q.get('pending', 0)} pending, "
                f"{q.get('failed', 0)} failed, "
                f"{q.get('synced', 0)} synced; "
                f"{out.get('total', 0)} matrix features. "
                f"Live connectivity unknown from durable state.")
    if a == "queue":
        if not out["rows"]:
            return "Offline queue is empty for that filter."
        return "\n".join(
            f"{r.get('id')} {r.get('kind')} {r.get('status')}"
            + (f" — {r['error']}" if r.get("error") else "")
            for r in out["rows"])
    if a == "matrix":
        if not out["matrix"]:
            return "No features at that offline level."
        return "\n".join(
            f"{r.get('feature')}: {r.get('level')} — {r.get('notes')}"
            for r in out["matrix"])
    if a == "explain":
        e = out.get("explain") or {}
        return (f"{e.get('feature')} offline: {e.get('level')} "
                f"({'may run' if e.get('allowed') else 'must not run'})"
                f" — {e.get('notes')}")
    result = out.get("result") or {}
    return str(result.get("summary") or result.get("message")
               or f"Sync drained: {result}")
