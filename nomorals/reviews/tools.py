"""Reviews tool + CLI surface — complete, coordinator-registerable.

Two registry tools (coordinator wires ``register`` into
``register_builtins``; nothing here edits the shared registry):

* ``reviews`` (``db.write``) — weekly/monthly/quarterly/yearly/
  period review building from caller rows (commitments/decisions/
  focus as JSON rows) or archived weeks, markdown rendering, the
  durable archive (put/list/get/remove/search/trend/compare/
  prune/doctor), and the scheduled weekly tick + job status.
* ``reviews_department`` (``fs.read``) — corporation verbs:
  health/qa/speed/parallel/demo/learning/status/capabilities/
  backends/metrics.

Honesty inherited from the builders: missing data is named, never
invented; an empty period reports zero weeks covered.  Every
dispatch returns a plain dict, records true-label department
learning, never raises into the registry.  CLI:
``python -m nomorals.reviews <action> [--json '{...}']``.
"""

from __future__ import annotations

import argparse
import json
import time
from types import SimpleNamespace
from typing import Any, Sequence

__all__ = ["register", "run_reviews_tool", "main", "ACTIONS",
           "TOOL_SPECS"]

ACTIONS = (
    "weekly", "monthly", "quarterly", "yearly", "period", "render",
    "archive_put", "archive_list", "archive_get", "archive_remove",
    "archive_search", "archive_trend", "archive_compare",
    "archive_prune", "archive_doctor", "tick", "job_status",
    "health", "qa", "speed", "parallel", "demo", "learning",
    "status", "capabilities", "backends", "metrics",
)

_CORP = ("health", "qa", "speed", "parallel", "demo", "learning",
         "status", "capabilities", "backends", "metrics")

TOOL_SPECS = (
    {"name": "reviews", "capability": "db.write",
     "description": "Periodic reviews: weekly/monthly/quarterly/"
                    "yearly/period synthesis from commitments/"
                    "decisions/focus rows or the durable archive, "
                    "markdown render, archive put/list/get/search/"
                    "trend/compare/prune/doctor, scheduled weekly "
                    "tick. action=<verb> plus verb fields (rows, "
                    "weeks, path, home, now)."},
    {"name": "reviews_department", "capability": "fs.read",
     "description": "Reviews department: health, QA, speed, "
                    "parallel lanes, demo, learning, status, "
                    "capabilities, backends, metrics. Complete "
                    "corporation, standalone-proven, true-label "
                    "learning."},
)


def _archive(path: str = "") -> Any:
    from .archive import ReviewArchive

    return ReviewArchive(path or None)


def _build_weekly(kw: dict[str, Any]) -> Any:
    from .review import build_weekly_review

    return build_weekly_review(
        commitments=kw.get("commitments"),
        decisions=kw.get("decisions"),
        focus=kw.get("focus"),
        now=kw.get("now"),
        week_start=kw.get("week_start"))


def _dispatch(action: str, kw: dict[str, Any]) -> dict[str, Any]:
    from . import department as dept

    if action in _CORP:
        return dept.run_reviews_department(action)
    if kw.get("path") is not None and not isinstance(kw.get("path"), str):
        return {"ok": False, "department": "reviews", "error": "path must be a string"}
    path = kw.get("path") or ""
    if action == "weekly":
        review = _build_weekly(kw)
        out: dict[str, Any] = {"ok": True, "review": review.to_dict(),
                               "markdown": review.render_markdown()}
        if kw.get("archive") is not None and not isinstance(kw.get("archive"), bool):
            return {"ok": False, "department": "reviews", "error": "archive must be a boolean"}
        if kw.get("archive"):
            out["archived"] = _archive(path).put(review)
        return out
    if action in ("monthly", "quarterly", "yearly", "period"):
        from .archive import build_period_review
        from .review import build_monthly_review, render_markdown

        weeks = kw.get("weeks")
        if weeks is None and (kw.get("from_archive") or action
                              in ("quarterly", "yearly", "period")):
            archive = _archive(path)
            archived = archive.weeks()
            counts = {"monthly": 4, "quarterly": 13, "yearly": 52}
            raw_n = kw.get("weeks_count")
            if raw_n is not None and (isinstance(raw_n, bool) or not isinstance(raw_n, int)):
                return {"ok": False, "department": "reviews", "error": "weeks_count must be an integer"}
            n = raw_n or counts.get(action, 0) or 0
            selected = archived[-n:] if n > 0 else archived
            if action == "period" and not n:
                selected = archived
            return build_period_review(
                selected, label=f"{action} ({len(selected)} weeks)")
        monthly = build_monthly_review(
            commitments=kw.get("commitments"),
            decisions=kw.get("decisions"), focus=kw.get("focus"),
            now=kw.get("now"), weeks=weeks)
        out = {"ok": True, "review": monthly.to_dict(),
               "markdown": render_markdown(monthly)}
        if kw.get("archive") is not None and not isinstance(kw.get("archive"), bool):
            return {"ok": False, "department": "reviews", "error": "archive must be a boolean"}
        if kw.get("archive"):
            out["archived"] = _archive(path).put(monthly)
        return out
    if action == "render":
        from .review import render_markdown

        review = kw.get("review")
        if review is None:
            review = _build_weekly(kw)
        return {"ok": True, "markdown": render_markdown(review)}
    if action == "archive_put":
        review = kw.get("review")
        if review is None:
            review = _build_weekly(kw)
        return {"ok": True, "archived": _archive(path).put(review)}
    if action == "archive_list":
        if kw.get("kind") is not None and not isinstance(kw.get("kind"), str):
            return {"ok": False, "department": "reviews", "error": "kind must be a string"}
        if kw.get("limit") is not None and (isinstance(kw.get("limit"), bool) or not isinstance(kw.get("limit"), int)):
            return {"ok": False, "department": "reviews", "error": "limit must be an integer"}
        rows = _archive(path).list(kind=kw.get("kind") or "",
                                   limit=kw.get("limit") or 0)
        return {"ok": True, "count": len(rows), "reviews": rows}
    if action == "archive_get":
        row = _archive(path).get(kw.get("id") or "")
        return {"ok": row is not None, "review": row}
    if action == "archive_remove":
        removed = _archive(path).remove(kw.get("id") or "")
        return {"ok": removed, "removed": removed}
    if action == "archive_search":
        rows = _archive(path).search(kw.get("query") or "")
        return {"ok": True, "count": len(rows), "reviews": rows}
    if action == "archive_trend":
        return {"ok": True, "trend": _archive(path).trend()}
    if action == "archive_compare":
        return {"ok": True, **_archive(path).compare(
            kw.get("first") or "", kw.get("second") or "")}
    if action == "archive_prune":
        return {"ok": True,
                "pruned": _archive(path).prune(
                    keep=kw.get("keep") or 0)}
    if action == "archive_doctor":
        return _archive(path).doctor()
    if action == "tick":
        from .jobs import run_weekly_review_tick_once

        if kw.get("home") is not None and not isinstance(kw.get("home"), str):
            return {"ok": False, "department": "reviews", "error": "home must be a string"}
        home = kw.get("home") or ""
        context = SimpleNamespace(
            settings=SimpleNamespace(home_path=home)) if home else None
        return run_weekly_review_tick_once(
            context=context, now=kw.get("now"),
            watermark_path=kw.get("watermark_path"))
    if action == "job_status":
        from .jobs import WEEKLY_REVIEW_JOB, WEEKLY_REVIEW_SPEC, WEEKLY_REVIEW_TOOL

        return {"ok": True, "job": WEEKLY_REVIEW_JOB,
                "spec": WEEKLY_REVIEW_SPEC, "tool": WEEKLY_REVIEW_TOOL,
                "archive": _archive(path).stats()}
    return {"ok": False, "department": "reviews",
            "error": "unknown reviews action",
            "actions": list(ACTIONS)}


def run_reviews_tool(action: str = "weekly",
                     **kwargs: Any) -> dict[str, Any]:
    """Dispatch one reviews verb; true-label learning, never raises."""
    if action is not None and not isinstance(action, str):
        return {"ok": False, "department": "reviews",
                "error": "action must be a string"}
    verb = (action or "weekly").strip().lower()
    started = time.perf_counter()
    try:
        result = _dispatch(verb, kwargs)
    except Exception as exc:  # noqa: BLE001 — named failure
        result = {"ok": False, "department": "reviews", "action": verb,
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
    result.setdefault("department", "reviews")
    result.setdefault("action", verb)
    return result


def register(registry: Any) -> dict[str, Any]:
    tools: dict[str, Any] = {}
    for spec in TOOL_SPECS:
        name = spec["name"]

        @registry.register(
            name, description=spec["description"],
            capability=spec["capability"],
            parameters={"action": "str — " + "|".join(ACTIONS)})
        def _tool(action: str = "weekly", _name: str = name,
                  **kwargs: Any) -> dict[str, Any]:
            return run_reviews_tool(action, **kwargs)

        tools[name] = _tool
    return tools


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m nomorals.reviews <action> [--json '{...}']``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.reviews",
        description="Periodic reviews: weekly/monthly/quarterly, "
                    "archive, tick, corporation proof.")
    parser.add_argument("action", nargs="?", default="demo",
                        help="|".join(ACTIONS) + "|json")
    parser.add_argument("--path", default="")
    parser.add_argument("--home", default="")
    parser.add_argument("--query", default="")
    parser.add_argument("--id", default="")
    parser.add_argument("--json", default="",
                        help="JSON object of verb fields")
    args = parser.parse_args(list(argv) if argv is not None else None)
    payload: dict[str, Any] = {}
    if args.json:
        try:
            payload = json.loads(args.json)
        except ValueError as exc:
            print(json.dumps({"ok": False, "error": "bad --json"}))
            return 2
        if not isinstance(payload, dict):
            print(json.dumps({"ok": False, "error": "--json must be an object"}))
            return 2
    for field in ("path", "home", "query", "id"):
        if getattr(args, field):
            payload[field] = getattr(args, field)
    action = "demo" if args.action == "json" else args.action
    from .query import REVIEWS_QUERY_ACTIONS, reviews_query
    if action in REVIEWS_QUERY_ACTIONS and action not in ACTIONS:
        qkw = {k: v for k, v in payload.items()
               if k in ("query", "id", "kind", "first", "second",
                        "weeks", "keep", "limit", "offset")}
        result = reviews_query(action, root=payload.get("home") or None, **qkw)
        print(json.dumps(result, indent=2, default=str))
        return 0 if result.get("ok") else 1
    result = run_reviews_tool(action, **payload)
    if action in ("weekly", "monthly", "render") \
            and result.get("ok") and not args.json \
            and result.get("markdown"):
        print(result["markdown"])
        return 0
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok", True) is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
