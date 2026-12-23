"""Offline tool + CLI surface — coordinator-registerable.

Two registry tools (the coordinator wires ``register`` into the
shared registry; nothing here edits it):

* ``offline_queue`` (``db.write``) — enqueue/enqueue_many/pending/
  stats/doctor/requeue_failed/clear_synced/prune over the durable
  queue, plus matrix/explain/register_feature.
* ``offline_department`` (``fs.read``) — corporation verbs:
  health/qa/proof/learning/metrics/lanes.

Every dispatch returns a plain dict, records true-label department
learning (success / ``errored``), and never raises into the
registry.  No network, no credentials: sync itself stays with the
host that owns the appliers (``agents.offline_host``).
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any, Optional, Sequence

__all__ = ["register", "run_offline_tool", "main", "ACTIONS", "TOOL_SPECS"]

ACTIONS = (
    "enqueue", "enqueue_many", "pending", "all", "stats", "doctor",
    "requeue_failed", "clear_synced", "prune", "matrix", "explain",
    "register_feature", "preview",
    "health", "qa", "proof", "learning", "metrics", "lanes",
)

_CORP = ("health", "qa", "proof", "learning", "metrics", "lanes")

TOOL_SPECS = (
    {"name": "offline_queue", "capability": "db.write",
     "description": "Durable offline action queue: enqueue (with "
                    "idempotency keys), enqueue_many in one "
                    "transaction, pending/stats/doctor, "
                    "requeue_failed, clear_synced, prune, plus the "
                    "degraded-capability matrix (matrix/explain/"
                    "register_feature) and sync preview."},
    {"name": "offline_department", "capability": "fs.read",
     "description": "Offline department: health, QA, standalone "
                    "proof, learning, metrics, lane posture. "
                    "Complete corporation, true-label learning."},
)


def _queue(root: str = "") -> Any:
    """The queue at ``root`` (default: the standard offline root)."""
    from .queue import OfflineQueue

    return OfflineQueue(Path(root) if root else None)


def _dispatch(action: str, kw: dict[str, Any]) -> dict[str, Any]:
    """One verb against the queue/matrix/department; may raise."""
    if action in _CORP:
        from . import department as dept

        if action == "health":
            return {"ok": True, **dept.health()}
        if action == "qa":
            return dept.qa_self_check()
        if action == "proof":
            return dept.self_proof()
        if action == "learning":
            return {"ok": True, **dept.learning_stats()}
        if action == "metrics":
            return {"ok": True, **dept.metrics()}
        return {"ok": True, "lanes": dept.lane_stats()}
    queue = _queue(str(kw.get("root") or ""))
    if action == "enqueue":
        row = queue.enqueue(
            str(kw.get("kind") or ""), kw.get("payload"),
            entity=str(kw.get("entity") or ""),
            base_version=kw.get("base_version"),
            idempotency_key=str(kw.get("idempotency_key") or ""))
        return {"ok": True, "action_row": row.to_dict()}
    if action == "enqueue_many":
        return queue.enqueue_many(kw.get("rows") or [])
    if action == "pending":
        rows = queue.pending()
        return {"ok": True, "count": len(rows),
                "pending": [a.to_dict() for a in rows]}
    if action == "all":
        rows = queue.all()
        return {"ok": True, "count": len(rows),
                "actions": [a.to_dict() for a in rows]}
    if action == "stats":
        return {"ok": True, **queue.stats()}
    if action == "doctor":
        return queue.doctor()
    if action == "requeue_failed":
        return {"ok": True, "requeued": queue.requeue_failed(
            max_attempts=kw.get("max_attempts"))}
    if action == "clear_synced":
        return {"ok": True, "dropped": queue.clear_synced()}
    if action == "prune":
        return {"ok": True, **queue.prune(
            keep_statuses=kw.get("keep_statuses") or ("pending",),
            older_than_s=kw.get("older_than_s"))}
    if action == "matrix":
        from .matrix import matrix_summary, matrix_table

        return {"ok": True, "matrix": matrix_table(),
                **matrix_summary()}
    if action == "explain":
        from .matrix import explain

        return {"ok": True, **explain(str(kw.get("feature") or ""))}
    if action == "register_feature":
        from .matrix import register_feature

        return {"ok": True, **register_feature(
            str(kw.get("feature") or ""), str(kw.get("level") or ""),
            str(kw.get("notes") or ""),
            replace=bool(kw.get("replace")))}
    if action == "preview":
        from .sync import SyncEngine

        engine = SyncEngine(queue, lambda action: None,
                            kw.get("versions") or {})
        return {"ok": True, **engine.preview()}
    return {"ok": False, "department": "offline",
            "error": f"unknown action {action!r}",
            "actions": list(ACTIONS)}


def run_offline_tool(action: str = "stats",
                     **kwargs: Any) -> dict[str, Any]:
    """Dispatch one offline verb; true-label learning, never raises."""
    verb = (action or "stats").strip().lower()
    started = time.perf_counter()
    try:
        result = _dispatch(verb, kwargs)
    except Exception as exc:  # noqa: BLE001 — named failure
        result = {"ok": False, "department": "offline", "action": verb,
                  "error": f"{type(exc).__name__}: {exc}"}
    if verb not in _CORP:
        try:
            from .department import record_outcome

            record_outcome(
                f"tool:{verb}", bool(result.get("ok")),
                detail=str(result.get("error") or "")[:200],
                latency_ms=(time.perf_counter() - started) * 1000,
                status=None if result.get("ok") else "errored")
        except Exception:  # noqa: BLE001 — fail-open
            pass
    result.setdefault("department", "offline")
    result.setdefault("action", verb)
    return result


def register(registry: Any) -> dict[str, Any]:
    """Register both tools with the shared registry (coordinator)."""
    tools: dict[str, Any] = {}
    for spec in TOOL_SPECS:
        name = spec["name"]

        @registry.register(
            name, description=spec["description"],
            capability=spec["capability"],
            parameters={"action": "str — " + "|".join(ACTIONS)})
        def _tool(action: str = "stats", _name: str = name,
                  **kwargs: Any) -> dict[str, Any]:
            return run_offline_tool(action, **kwargs)

        tools[name] = _tool
    return tools


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ``python -m nomorals.offline.tools <action> [--json ...]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.offline.tools",
        description="Offline queue/matrix tool surface.")
    parser.add_argument("action", nargs="?", default="stats",
                        help="|".join(ACTIONS))
    parser.add_argument("--root", default="")
    parser.add_argument("--kind", default="")
    parser.add_argument("--feature", default="")
    parser.add_argument("--json", default="",
                        help="JSON object of verb fields")
    args = parser.parse_args(list(argv) if argv is not None else None)
    payload: dict[str, Any] = {}
    if args.json:
        try:
            payload = json.loads(args.json)
        except ValueError as exc:
            print(json.dumps({"ok": False, "error": f"bad --json: {exc}"}))
            return 2
    for field in ("root", "kind", "feature"):
        if getattr(args, field):
            payload[field] = getattr(args, field)
    result = run_offline_tool(args.action, **payload)
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok", True) is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
