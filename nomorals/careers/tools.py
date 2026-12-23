"""Careers tool + CLI surface — complete, coordinator-registerable.

Two registry tools (coordinator wires ``register`` into
``register_builtins``; nothing here edits the shared registry):

* ``careers`` (``db.write``) — the owner's pipeline verbs: board,
  list, add/add_many, move/move_many, note, next_action, attach_cv,
  remove, resolve, search, funnel, analytics (parallel shards),
  attention, duplicates, export (json/csv), import, stages, doctor.
* ``careers_department`` (``fs.read``) — corporation verbs:
  health/qa/speed/parallel/demo/learning/status/capabilities/
  backends/metrics.

References resolve the board way (id, unique prefix, ``#n``, unique
company/role substring); ambiguity is named with candidates, never
guessed.  Every dispatch returns a plain dict, records true-label
department learning (success / ``errored``), and never raises into
the registry.  CLI: ``python -m nomorals.careers <action>
[--json '{...}']``.
"""

from __future__ import annotations

import argparse
import json
import time
from typing import Any, Optional, Sequence

__all__ = ["register", "run_careers_tool", "main", "ACTIONS",
           "TOOL_SPECS"]

ACTIONS = (
    "board", "list", "add", "add_many", "move", "move_many", "note",
    "next_action", "attach_cv", "remove", "resolve", "search",
    "funnel", "analytics", "attention", "duplicates", "export",
    "import", "import_csv", "merge", "reopen", "cohorts",
    "reminders", "prep", "offers",
    "stages", "doctor",
    "health", "qa", "speed", "parallel", "demo", "learning",
    "status", "capabilities", "backends", "metrics",
)

_CORP = ("health", "qa", "speed", "parallel", "demo", "learning",
         "status", "capabilities", "backends", "metrics")

TOOL_SPECS = (
    {"name": "careers", "capability": "db.write",
     "description": "Owner career pipeline: board/list/add/move/"
                    "note/next_action/attach_cv/remove/search/"
                    "funnel/analytics/attention/duplicates/export/"
                    "import/stages/doctor, bulk add/move with "
                    "per-row isolation. Refs: id, prefix, #n, or "
                    "unique company/role text. action=<verb> plus "
                    "verb fields (company, role, ref, stage, path)."},
    {"name": "careers_department", "capability": "fs.read",
     "description": "Careers department: health, QA, speed, "
                    "parallel lanes, demo, learning, status, "
                    "capabilities, backends, metrics. Complete "
                    "corporation, standalone-proven, true-label "
                    "learning."},
)


def _store(path: str = "") -> Any:
    from .store import CareerStore

    return CareerStore(path or None)


def _resolve(store: Any, ref: str) -> Any:
    from .surface import resolve_application, unknown_application_text

    app, candidates = resolve_application(store, ref)
    if app is None:
        raise ValueError(unknown_application_text(ref, candidates))
    return app


def _dispatch(action: str, kw: dict[str, Any]) -> dict[str, Any]:
    from . import department as dept

    if action in _CORP:
        return dept.run_careers_department(action)
    store = _store(str(kw.get("path") or ""))
    if action == "board":
        from .surface import render_pipeline_board

        return {"ok": True, "board": render_pipeline_board(store)}
    if action == "list":
        apps = store.list(
            include_closed=bool(kw.get("include_closed", True)))
        return {"ok": True, "count": len(apps),
                "applications": [a.to_dict() for a in apps]}
    if action == "add":
        app = store.add(
            str(kw.get("company") or ""), str(kw.get("role") or ""),
            source=str(kw.get("source") or ""),
            link=str(kw.get("link") or ""),
            stage=str(kw.get("stage") or "saved"),
            next_action=str(kw.get("next_action") or ""),
            next_action_due=kw.get("next_action_due"))
        return {"ok": True, "application": app.to_dict()}
    if action == "add_many":
        return store.add_many(kw.get("rows") or kw.get("applications")
                              or [])
    if action == "move":
        app = _resolve(store, str(kw.get("ref") or kw.get("id") or ""))
        moved = store.move(app.id, str(kw.get("stage") or ""),
                           note=str(kw.get("note") or ""))
        return {"ok": True, "application": moved.to_dict()}
    if action == "move_many":
        return store.move_many(kw.get("moves") or [])
    if action == "note":
        app = _resolve(store, str(kw.get("ref") or kw.get("id") or ""))
        noted = store.add_note(app.id, str(kw.get("text") or ""))
        return {"ok": True, "application": noted.to_dict()}
    if action == "next_action":
        app = _resolve(store, str(kw.get("ref") or kw.get("id") or ""))
        updated = store.set_next_action(
            app.id, str(kw.get("text") or kw.get("next_action") or ""),
            kw.get("due") if kw.get("due") is not None
            else kw.get("next_action_due"))
        return {"ok": True, "application": updated.to_dict()}
    if action == "attach_cv":
        app = _resolve(store, str(kw.get("ref") or kw.get("id") or ""))
        updated = store.attach_cv(
            app.id, str(kw.get("artifact_id") or kw.get("cv") or ""))
        return {"ok": True, "application": updated.to_dict()}
    if action == "remove":
        app = _resolve(store, str(kw.get("ref") or kw.get("id") or ""))
        return {"ok": True, "removed": store.remove(app.id),
                "id": app.id}
    if action == "resolve":
        from .surface import resolve_application

        app, candidates = resolve_application(
            store, str(kw.get("ref") or ""))
        return {"ok": app is not None,
                "application": app.to_dict() if app else None,
                "candidates": [c.to_dict() for c in candidates]}
    if action == "search":
        apps = store.search(
            str(kw.get("query") or ""), stage=str(kw.get("stage") or ""),
            source=str(kw.get("source") or ""),
            include_closed=bool(kw.get("include_closed", True)))
        return {"ok": True, "count": len(apps),
                "applications": [a.to_dict() for a in apps]}
    if action == "funnel":
        return {"ok": True, "funnel": store.funnel_counts(),
                "total": len(store.list())}
    if action == "analytics":
        from .analytics import analytics_parallel

        return {"ok": True, "analytics": analytics_parallel(
            store.list(), workers=kw.get("workers"))}
    if action == "attention":
        from .analytics import attention_queue

        return {"ok": True, **attention_queue(store)}
    if action == "duplicates":
        return {"ok": True, "duplicates": store.find_duplicates()}
    if action == "export":
        from .analytics import export_csv, export_rows

        if str(kw.get("format") or "json").lower() == "csv":
            return {"ok": True, "format": "csv",
                    "csv": export_csv(store)}
        return {"ok": True, "format": "json",
                "applications": export_rows(store)}
    if action == "import":
        from .analytics import import_rows

        return import_rows(store, kw.get("rows")
                           or kw.get("applications") or [],
                           dedupe=bool(kw.get("dedupe", True)))
    if action == "stages":
        from .store import STAGE_PROGRESS, STAGES, TERMINAL_STAGES
        from .surface import render_stages

        return {"ok": True, "stages": list(STAGES),
                "terminal": list(TERMINAL_STAGES),
                "progress": STAGE_PROGRESS, "text": render_stages()}
    if action == "import_csv":
        from .analytics import import_csv

        return import_csv(store, str(kw.get("csv") or kw.get("text") or ""),
                          dedupe=bool(kw.get("dedupe", True)))
    if action == "merge":
        keep = _resolve(store, str(kw.get("keep") or kw.get("keep_id") or ""))
        other = _resolve(store, str(kw.get("merge") or kw.get("merge_id") or ""))
        return store.merge_duplicates(keep.id, other.id)
    if action == "reopen":
        app = _resolve(store, str(kw.get("ref") or kw.get("id") or ""))
        reopened = store.reopen(
            app.id, stage=str(kw.get("stage") or "applied"),
            note=str(kw.get("note") or ""))
        return {"ok": True, "application": reopened.to_dict(),
                "reopened_from": app.id}
    if action == "cohorts":
        from .analytics import cohort_analytics

        return {"ok": True, **cohort_analytics(store.list())}
    if action == "reminders":
        from .reminders import reminder_plan

        return {"ok": True, "plan": reminder_plan(
            store.list(), limit=kw.get("limit"))}
    if action == "prep":
        from .reminders import interview_prep

        app = _resolve(store, str(kw.get("ref") or kw.get("id") or ""))
        return {"ok": True, **interview_prep(app)}
    if action == "offers":
        from .reminders import offer_decisions

        return {"ok": True, "offers": offer_decisions(store.list())}
    if action == "doctor":
        return store.doctor()
    return {"ok": False, "department": "careers",
            "error": f"unknown action {action!r}",
            "actions": list(ACTIONS)}


def run_careers_tool(action: str = "board",
                     **kwargs: Any) -> dict[str, Any]:
    """Dispatch one careers verb; true-label learning, never raises."""
    verb = (action or "board").strip().lower()
    started = time.perf_counter()
    try:
        result = _dispatch(verb, kwargs)
    except Exception as exc:  # noqa: BLE001 — named failure
        result = {"ok": False, "department": "careers", "action": verb,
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
    result.setdefault("department", "careers")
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
        def _tool(action: str = "board", _name: str = name,
                  **kwargs: Any) -> dict[str, Any]:
            return run_careers_tool(action, **kwargs)

        tools[name] = _tool
    return tools


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ``python -m nomorals.careers <action> [--json '{...}']``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.careers",
        description="Careers pipeline: board, add, move, analytics, "
                    "corporation proof.")
    parser.add_argument("action", nargs="?", default="demo",
                        help="|".join(ACTIONS) + "|json")
    parser.add_argument("--company", default="")
    parser.add_argument("--role", default="")
    parser.add_argument("--ref", default="")
    parser.add_argument("--stage", default="")
    parser.add_argument("--query", default="")
    parser.add_argument("--text", default="")
    parser.add_argument("--path", default="")
    parser.add_argument("--json", default="",
                        help="JSON object of verb fields")
    args = parser.parse_args(list(argv) if argv is not None else None)
    payload: dict[str, Any] = {}
    if args.json:
        try:
            payload = json.loads(args.json)
        except ValueError as exc:
            print(json.dumps({"ok": False,
                              "error": f"bad --json: {exc}"}))
            return 2
    for field in ("company", "role", "ref", "stage", "query", "text",
                  "path"):
        if getattr(args, field):
            payload[field] = getattr(args, field)
    action = "demo" if args.action == "json" else args.action
    result = run_careers_tool(action, **payload)
    if action == "board" and result.get("ok") and not args.json:
        print(result["board"])
        return 0
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok", True) is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
