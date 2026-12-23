"""People tool + CLI surface — coordinator-registerable.

Two registry tools (the coordinator wires ``register``; nothing
here edits the shared registry):

* ``people`` (``db.write``) — list/search/show/add/note/closeness/
  status plus insights (distribution/reconnect/graph/neighbours/
  path/duplicates), merge, obligation status, export/import,
  doctor — over the one :class:`PeopleService` front door.
* ``people_department`` (``fs.read``) — corporation verbs:
  health/qa/proof/learning/metrics/lanes.

Every dispatch returns a plain dict, records true-label department
learning, and never raises into the registry.  Isolated state via
``db_path``/``home`` fields.
"""

from __future__ import annotations

import argparse
import json
import time
from typing import Any, Optional, Sequence

__all__ = ["register", "run_people_tool", "main", "ACTIONS", "TOOL_SPECS"]

ACTIONS = (
    "list", "search", "show", "add", "note", "closeness", "status",
    "distribution", "reconnect", "graph", "neighbours", "path",
    "duplicates", "merge", "obligation_status", "export", "import",
    "doctor",
    "health", "qa", "proof", "learning", "metrics", "lanes",
)

_CORP = ("health", "qa", "proof", "learning", "metrics", "lanes")

TOOL_SPECS = (
    {"name": "people", "capability": "db.write",
     "description": "People identity spine: list/search/show/add/"
                    "note/closeness/status, insights (distribution/"
                    "reconnect/graph/neighbours/path/duplicates), "
                    "merge duplicates, obligation lifecycle, "
                    "export/import, doctor."},
    {"name": "people_department", "capability": "fs.read",
     "description": "People department: health, QA, standalone "
                    "proof, learning, metrics, lane posture."},
)


def _service(kw: dict[str, Any]) -> Any:
    """A PeopleService over the requested db_path/home."""
    from .service import PeopleService

    return PeopleService(db_path=kw.get("db_path") or None,
                         home=kw.get("home") or None)


def _dispatch(action: str, kw: dict[str, Any]) -> dict[str, Any]:
    """One verb against the service/store/insights; may raise."""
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
    service = _service(kw)
    try:
        store = service.store
        if action == "list":
            rows = service.list(limit=kw.get("limit"))
            return {"ok": True, "count": len(rows), "people": rows}
        if action == "search":
            rows = service.search(str(kw.get("query") or ""),
                                  limit=kw.get("limit"))
            return {"ok": True, "count": len(rows), "people": rows}
        if action == "show":
            person = service.show(str(kw.get("ref") or ""))
            return {"ok": person is not None, "person": person}
        if action == "add":
            return {"ok": True, "person": service.add(
                str(kw.get("name") or ""),
                person_id=str(kw.get("person_id") or ""))}
        if action == "note":
            result = service.note(str(kw.get("ref") or ""),
                                  str(kw.get("text") or ""))
            return {"ok": result is not None, **(result or {})}
        if action == "closeness":
            return service.closeness(str(kw.get("ref") or ""),
                                     limit=kw.get("limit"))
        if action == "status":
            return service.status()
        if action == "distribution":
            from .insights import closeness_distribution

            return {"ok": True,
                    **closeness_distribution(store.all_people())}
        if action == "reconnect":
            from .insights import reconnect_plan

            return {"ok": True, "plan": reconnect_plan(
                store.all_people(), limit=kw.get("limit"))}
        if action == "graph":
            from .insights import relationship_graph

            return {"ok": True, **relationship_graph(store)}
        if action == "neighbours":
            from .insights import neighbours

            return {"ok": True, **neighbours(
                store, str(kw.get("person_id") or kw.get("ref") or ""),
                depth=int(kw.get("depth") or 1))}
        if action == "path":
            from .insights import path_between

            return path_between(store, str(kw.get("start") or ""),
                                str(kw.get("goal") or ""))
        if action == "duplicates":
            from .insights import duplicate_candidates

            return {"ok": True, "candidates": duplicate_candidates(
                store.all_people())}
        if action == "merge":
            return store.merge_people(str(kw.get("keep_id") or ""),
                                      str(kw.get("merge_id") or ""))
        if action == "obligation_status":
            row = store.set_obligation_status(
                int(kw.get("obligation_id") or 0),
                str(kw.get("status") or ""))
            return {"ok": row is not None, "obligation": row}
        if action == "export":
            return {"ok": True, "people": store.export_rows()}
        if action == "import":
            return store.import_rows(kw.get("people")
                                     or kw.get("rows") or [])
        if action == "doctor":
            return store.doctor()
        return {"ok": False, "department": "people",
                "error": f"unknown action {action!r}",
                "actions": list(ACTIONS)}
    finally:
        service.close()


def run_people_tool(action: str = "status",
                    **kwargs: Any) -> dict[str, Any]:
    """Dispatch one people verb; true-label learning, never raises."""
    verb = (action or "status").strip().lower()
    started = time.perf_counter()
    try:
        result = _dispatch(verb, kwargs)
    except Exception as exc:  # noqa: BLE001 — named failure
        result = {"ok": False, "department": "people", "action": verb,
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
    result.setdefault("department", "people")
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
        def _tool(action: str = "status", _name: str = name,
                  **kwargs: Any) -> dict[str, Any]:
            return run_people_tool(action, **kwargs)

        tools[name] = _tool
    return tools


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ``python -m nomorals.people.tools <action> [--json ...]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.people.tools",
        description="People spine tool surface.")
    parser.add_argument("action", nargs="?", default="status",
                        help="|".join(ACTIONS))
    parser.add_argument("--db-path", default="")
    parser.add_argument("--home", default="")
    parser.add_argument("--ref", default="")
    parser.add_argument("--name", default="")
    parser.add_argument("--query", default="")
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
    for field in ("home", "ref", "name", "query"):
        if getattr(args, field):
            payload[field] = getattr(args, field)
    if args.db_path:
        payload["db_path"] = args.db_path
    result = run_people_tool(args.action, **payload)
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok", True) is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
