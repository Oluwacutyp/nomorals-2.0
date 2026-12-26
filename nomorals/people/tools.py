"""People tool + CLI surface — coordinator-registerable.

Two registry tools (the coordinator wires ``register``; nothing
here edits the shared registry):

* ``people`` (``db.write``) — the composed ``people_query``
  verbs (wave 232): status/home/actions/list/search/show/
  closeness/distribution/reconnect/graph/neighbours/path/
  duplicates/config/capabilities/doctor plus add/note/link/
  gift/obligation/obligation_status/merge/import/export.
* ``people_department`` (``fs.read``) — corporation verbs:
  health/qa/proof/learning/metrics/lanes.

Every dispatch delegates to the one query, returns a plain
dict with legacy shapes rebuilt, records true-label
department learning, and never raises into the registry.
Isolated state via ``db_path``/``home`` fields.
"""

from __future__ import annotations

import argparse
import json
import time
from typing import Any, Sequence

__all__ = ["register", "run_people_tool", "main", "ACTIONS", "TOOL_SPECS"]

ACTIONS = (
    "status", "home", "actions", "list", "search", "show",
    "closeness", "distribution", "reconnect", "graph",
    "neighbours", "path", "duplicates", "config",
    "capabilities", "doctor",
    "add", "note", "link", "gift", "obligation",
    "obligation_status", "merge", "import", "export",
    "health", "qa", "proof", "learning", "metrics", "lanes",
)

_CORP = ("health", "qa", "proof", "learning", "metrics", "lanes")
_FIELDS = {
    "db_path", "home", "actor", "query", "q", "ref", "name",
    "person_id", "text", "note", "other_ref", "kind",
    "description", "direction", "value_minor", "currency",
    "date", "what", "deadline", "commitment_id",
    "obligation_id", "status", "keep_id", "merge_id",
    "confirm", "rows", "people", "depth", "days",
    "min_closeness", "limit", "offset", "start", "goal",
}

TOOL_SPECS = (
    {"name": "people", "capability": "db.write",
     "description": "People identity spine: status/home/actions/"
                    "list/search/show/closeness, insights "
                    "(distribution/reconnect/graph/neighbours/"
                    "path/duplicates), add/note/link/gift/"
                    "obligation, merge duplicates, obligation "
                    "lifecycle, export/import, doctor — one "
                    "composed people_query."},
    {"name": "people_department", "capability": "fs.read",
     "description": "People department: health, QA, standalone "
                    "proof, learning, metrics, lane posture."},
)


def _dispatch(action: str, kw: dict[str, Any]) -> dict[str, Any]:
    """One verb against the composed query; may raise."""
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
    from .query import people_query
    from .service import people_config

    fields: dict[str, Any] = {}
    if kw.get("home"):
        fields["home"] = kw["home"]
    if kw.get("db_path"):
        fields["store_path"] = kw["db_path"]
    if "actor" in kw:
        fields["actor"] = kw["actor"]
    for name in ("kind", "description", "direction",
                 "value_minor", "currency", "date", "what",
                 "deadline", "commitment_id", "obligation_id",
                 "status", "keep_id", "merge_id", "confirm",
                 "depth", "days", "min_closeness", "offset"):
        if name in kw:
            fields[name] = kw[name]
    ref = kw.get("ref", kw.get("name", kw.get("person_id")))
    if action in ("show", "note", "closeness", "link", "gift",
                  "obligation", "neighbours"):
        if ref is not None:
            fields["ref"] = ref
    if action == "path":
        fields["ref"] = kw.get("start", ref)
        fields["other_ref"] = kw.get("goal", kw.get("other_ref"))
    if action == "link" and kw.get("other_ref") is not None:
        fields["other_ref"] = kw["other_ref"]
    if action == "add":
        if kw.get("name") is not None:
            fields["name"] = kw["name"]
        if kw.get("person_id") is not None:
            fields["person_id"] = kw["person_id"]
    if action == "note":
        text = kw.get("text", kw.get("note"))
        if text is not None:
            fields["text"] = text
    query = kw.get("query", kw.get("q"))
    if query is not None and action in ("search", "list",
                                        "actions",
                                        "capabilities",
                                        "department"):
        fields["query"] = query
    if action == "import":
        fields["rows"] = kw.get("rows", kw.get("people"))
    if action == "merge" and "confirm" not in fields:
        fields["confirm"] = True
    limit = kw.get("limit")
    if limit is not None:
        if isinstance(limit, bool) or not isinstance(limit, int) \
                or limit < 0:
            return {"ok": False,
                    "error": "limit must be a non-negative "
                             "integer (0 = unlimited)"}
        fields["limit"] = limit or 1_000_000
    else:
        cap = people_config()["max_results"]
        fields["limit"] = cap if cap > 0 and action in (
            "list", "search", "closeness") else 1_000_000
    out = people_query(action, **fields)
    if not out.get("ok"):
        result = {"ok": False, "error": out.get("error"),
                  "error_kind": out.get("error_kind")}
        if out.get("ambiguous"):
            result["ambiguous"] = True
            result["candidates"] = out.get("candidates", [])
        if action == "show":
            result["person"] = None
        if action == "path":
            result["path"] = []
        return result
    # Legacy shapes rebuilt at this surface.
    if action in ("list", "search", "export"):
        people = out.get("people", [])
        return {"ok": True, "count": len(people),
                "total": out.get("total"), "people": people}
    if action in ("show", "add"):
        return {"ok": True, "person": out.get("person")}
    if action == "note":
        return {"ok": True, "person": out.get("person"),
                "note_id": out.get("note_id"),
                "note": out.get("note")}
    if action == "closeness":
        if out.get("person"):
            return {"ok": True, "person": out["person"]}
        return {"ok": True, "ranking": out.get("ranking", []),
                "needs_reconnect": out.get("needs_reconnect", []),
                "reconnect_days": out.get("reconnect_days"),
                "reconnect_min_closeness": out.get(
                    "reconnect_min_closeness")}
    if action == "status":
        return {"ok": True, "store": "people.sqlite",
                **(out.get("status") or {})}
    if action == "distribution":
        return {"ok": True, **(out.get("distribution") or {})}
    if action == "reconnect":
        return {"ok": True, "plan": out.get("plan", [])}
    if action == "graph":
        return {"ok": True, **(out.get("graph") or {})}
    if action == "neighbours":
        return {"ok": True, "person_id": out.get("person_id"),
                "depth": out.get("depth"),
                "neighbours": out.get("neighbours", [])}
    if action == "path":
        return {"ok": True, "path": out.get("path", []),
                "hops": out.get("hops")}
    if action == "duplicates":
        return {"ok": True,
                "candidates": out.get("candidates", [])}
    if action == "merge":
        return {"ok": True, "kept": out.get("kept"),
                "merged_id": out.get("merged_id")}
    if action == "obligation_status":
        return {"ok": True, "obligation": out.get("obligation")}
    if action == "import":
        return {"ok": bool(out.get("import_ok")),
                "inserted": out.get("inserted", 0),
                "total": out.get("import_total", 0),
                "errors": out.get("errors", [])}
    if action == "doctor":
        return {"ok": out.get("status_text") == "ok",
                **(out.get("doctor") or {})}
    return out


def run_people_tool(action: str = "status",
                    **kwargs: Any) -> dict[str, Any]:
    """Dispatch one people verb; true-label learning, never raises."""
    if action is not None and not isinstance(action, str):
        return {"ok": False, "department": "people",
                "error": "action must be a string",
                "actions": list(ACTIONS)}
    verb = (action or "status").strip().lower().replace("-", "_")
    if verb == "neighbors":
        verb = "neighbours"
    unknown = sorted(set(kwargs) - _FIELDS)
    if unknown:
        return {"ok": False, "department": "people",
                "action": verb,
                "error": "unknown field(s): " + ", ".join(unknown),
                "actions": list(ACTIONS)}
    if verb not in ACTIONS:
        return {"ok": False, "department": "people",
                "action": verb,
                "error": "unknown people action — "
                         + " | ".join(ACTIONS),
                "actions": list(ACTIONS)}
    started = time.perf_counter()
    try:
        result = _dispatch(verb, kwargs)
    except Exception as exc:  # noqa: BLE001 — named failure
        result = {"ok": False, "department": "people",
                  "action": verb,
                  "error": f"people failed ({type(exc).__name__})"}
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


def main(argv: Sequence[str] | None = None) -> int:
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
        except ValueError:
            print(json.dumps({"ok": False,
                              "error": "bad --json"}))
            return 2
        if not isinstance(payload, dict):
            print(json.dumps({"ok": False,
                              "error": "--json must be an object"}))
            return 2
    for field in ("home", "ref", "name", "query"):
        if getattr(args, field):
            payload[field] = getattr(args, field)
    if args.db_path:
        payload["db_path"] = args.db_path
    result = run_people_tool(args.action, **payload)
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok", True) is not False else 1
