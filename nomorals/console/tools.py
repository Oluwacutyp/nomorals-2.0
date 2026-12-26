"""Console tool + CLI surface — coordinator-registerable.

The console department had specialists and a ``tool_spec`` but no
dispatchable registry surface of its own.  Two tools (the
coordinator wires ``register``; nothing here edits the registry):

* ``console`` (``fs.read``) — render views/panels in parallel
  lanes, run command batches on the owner lane, fuzzy search /
  completion batches, event-buffer stats, transcript export and
  accessible plain-text summaries.
* ``console_department`` (``fs.read``) — corporation verbs:
  health/qa/proof/learning/metrics/lanes.

Every dispatch returns a plain dict, records true-label department
learning, and never raises into the registry.  No terminal
takeover, no network, no credentials — snapshots are injected
data, commands run through the caller's handler or the built-in
console command handler over an empty snapshot.
"""

from __future__ import annotations

import argparse
import json
import time
from typing import Any, Sequence

__all__ = ["register", "run_console_tool", "main", "ACTIONS", "TOOL_SPECS"]

ACTIONS = (
    "views", "panels", "commands", "search", "complete",
    "event_stats", "transcript", "plain_summary", "themes",
    "health", "qa", "proof", "learning", "metrics", "lanes",
)

_CORP = ("health", "qa", "proof", "learning", "metrics", "lanes")

TOOL_SPECS = (
    {"name": "console", "capability": "fs.read",
     "description": "Console surface: parallel view/panel rendering, "
                    "owner-lane command batches, fuzzy search and "
                    "completion batches, event-buffer stats, "
                    "transcript export, plain-text summaries, themes."},
    {"name": "console_department", "capability": "fs.read",
     "description": "Console department: health, QA, standalone "
                    "proof (serial vs parallel, owner lane under "
                    "saturation), learning, metrics, lane posture."},
)


def _dispatch(action: str, kw: dict[str, Any]) -> dict[str, Any]:
    """One verb against the department specialists; may raise."""
    from . import department as dept

    if action in _CORP:
        if action == "health":
            return {"ok": True, **dept.health(kw.get("snapshot"))}
        if action == "qa":
            return dept.qa_self_check()
        if action == "proof":
            return dept.self_proof()
        if action == "learning":
            return {"ok": True, **dept.learning_stats()}
        if action == "metrics":
            return {"ok": True, **dept.metrics()}
        return {"ok": True, "lanes": dept.lane_stats()}
    if action == "views":
        views = kw.get("views") or ["status", "jobs", "health"]
        rendered = dept.render_views_many(
            kw.get("snapshot") or {}, views,
            workers=kw.get("workers"), owner=bool(kw.get("owner")))
        return {"ok": len(rendered) == len(views), "views": rendered}
    if action == "panels":
        snapshot = kw.get("snapshot") or {}
        providers = {
            name: (lambda name=name: snapshot.get(name))
            for name in (kw.get("panels") or list(snapshot))}
        return {"ok": True, "panels": dept.render_panels(
            providers, workers=kw.get("workers"))}
    if action == "commands":
        from .commands import ConsoleCommands

        handler = ConsoleCommands(lambda: kw.get("snapshot") or {})
        results = dept.run_commands_many(
            handler.handle, kw.get("commands") or [],
            workers=kw.get("workers"))
        return {"ok": all(r["ok"] for r in results), "results": results}
    if action == "search":
        from .discovery import CommandRegistry

        registry = CommandRegistry()
        registry.load_from_console()
        return {"ok": True, "hits": dept.search_many(
            registry, kw.get("queries") or [],
            limit=int(kw.get("limit") or 8),
            workers=kw.get("workers"))}
    if action == "complete":
        return {"ok": True, "candidates": dept.complete_many(
            kw.get("prefixes") or [], workers=kw.get("workers"))}
    if action == "event_stats":
        return {"ok": True, "events": dept.event_stats()}
    if action == "transcript":
        from .transcript import export_transcript

        return {"ok": True, "transcript": export_transcript(
            kw.get("events") or [],
            format=str(kw.get("format") or "markdown"),
            title=str(kw.get("title") or "console session"),
            width=int(kw.get("width") or 0))}
    if action == "plain_summary":
        from .transcript import plain_summary

        return {"ok": True, "summary": plain_summary(
            kw.get("snapshot") or {}, width=int(kw.get("width") or 0))}
    if action == "themes":
        from .themes import list_themes, theme_name

        return {"ok": True, "themes": list_themes(),
                "active": theme_name()}
    # Wave 278: parity verbs delegate to the one validated
    # query under the local tool scope; legacy verbs above keep
    # their exact shapes.
    from .query import CONSOLE_QUERY_ACTIONS, console_query

    if action in CONSOLE_QUERY_ACTIONS:
        kw.setdefault("tenant_id", "local-tool")
        kw.setdefault("owner_id", "owner")
        return console_query(action, **kw)
    return {"ok": False, "department": "console",
            "error": f"unknown action {action!r}",
            "actions": list(ACTIONS)
            + list(CONSOLE_QUERY_ACTIONS)}


def run_console_tool(action: str = "health",
                     **kwargs: Any) -> dict[str, Any]:
    """Dispatch one console verb; true-label learning, never raises."""
    verb = (action or "health").strip().lower()
    started = time.perf_counter()
    try:
        result = _dispatch(verb, kwargs)
    except Exception as exc:  # noqa: BLE001 — named failure
        result = {"ok": False, "department": "console", "action": verb,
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
    result.setdefault("department", "console")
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
        def _tool(action: str = "health", _name: str = name,
                  **kwargs: Any) -> dict[str, Any]:
            return run_console_tool(action, **kwargs)

        tools[name] = _tool
    return tools


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m nomorals.console.tools <action> [--json ...]``.

    Standalone demo/doctor/proof ride the same dispatch: the
    department proves itself alone, hermetically.
    """
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.console.tools",
        description="Console tool surface + standalone proof.")
    parser.add_argument("action", nargs="?", default="health",
                        help="|".join(ACTIONS) + "|demo|doctor")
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
    action = {"demo": "proof", "doctor": "qa"}.get(args.action,
                                                   args.action)
    result = run_console_tool(action, **payload)
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok", True) is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
