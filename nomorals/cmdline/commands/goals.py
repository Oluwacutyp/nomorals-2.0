"""``nm goals`` — the goal-class board (WS2).

CLI parity for the chat ``/goals`` surface: the user-goal tracker's
goals grouped by domain class, its briefing / weekly review / focus
ranking, and create / re-file with a class.  Wave 228: every verb
delegates to the one composed ``goals_query`` (the same query
behind chat ``/goals``, the brain ``goal_class`` tool and
``GET/POST /v1/devon/goals``), legacy text/JSON shapes kept.
(``nm goal`` stays the agent GoalSystem; ``nm idea`` stays idea
capture; /goal in chat stays finance savings goals.)
"""

from __future__ import annotations

__all__ = [
    "_cmd_goals",
]

import argparse
from typing import Any

from ..emit import _emit


def _cmd_goals(args: argparse.Namespace, context: Any) -> int:
    """Goals CLI: list|briefing|review|focus|progress|add|class|
    classes|checkin|checkins|milestones + wave-228 parity verbs
    status|actions|search|show|complete|health|audit|due|history|
    pause|resume|archive|unarchive|abandon|delete."""
    from ...goals import GoalTracker
    from ...goals.query import goals_query

    tracker = GoalTracker(context.db)
    user = getattr(args, "user", "") or "owner"
    action = getattr(args, "action", "list") or "list"
    arg = getattr(args, "arg", "") or ""
    arg2 = getattr(args, "arg2", "") or ""
    if not isinstance(action, str) or not isinstance(arg, str) \
            or not isinstance(arg2, str) \
            or not isinstance(user, str):
        _emit(args, {"error": "usage"},
              "goals: arguments must be strings")
        return 1
    limit_raw = getattr(args, "limit", "") or ""
    offset_raw = getattr(args, "offset", "") or ""
    try:
        limit = int(limit_raw) if str(limit_raw).strip() else 1_000_000
        offset = int(offset_raw) if str(offset_raw).strip() else 0
    except (TypeError, ValueError):
        _emit(args, {"error": "usage"},
              "goals: --limit/--offset must be integers")
        return 1

    def run(qaction: str, **fields: Any) -> dict[str, Any]:
        return goals_query(qaction, tracker=tracker,
                           user_id=user, limit=limit,
                           offset=offset, **fields)

    def fail(out: dict[str, Any]) -> int:
        message = str(out.get("error") or "goals failed")
        _emit(args, {"error": message}, message)
        return 1

    if action in ("list", "board"):
        out = run("board", goal_class=arg or None)
        if not out.get("ok"):
            # Legacy: an unknown class named the class typed.
            if "unknown goal class" in str(out.get("error")):
                message = (f"unknown goal class {arg.strip().lower()!r} "
                           f"— nm goals classes lists them")
                _emit(args, {"error": message}, message)
                return 1
            return fail(out)
        _emit(args, {"board": out["text"]}, out["text"])
        return 0
    if action in ("briefing", "review", "focus", "checkins"):
        out = run(action)
        if not out.get("ok"):
            return fail(out)
        _emit(args, {action: out["text"]}, out["text"])
        return 0
    if action in ("status", "actions", "health", "audit", "due"):
        out = run(action, query=getattr(args, "query", "") or ""
                  if action == "actions" else None)
        if not out.get("ok"):
            return fail(out)
        _emit(args, {action: out["reply"]}, out["reply"])
        return 0
    if action == "search":
        words = (getattr(args, "query", "") or "") or arg
        if not words:
            _emit(args, {"error": "usage"},
                  "usage: nm goals search <words>")
            return 1
        out = run("search", query=words)
        if not out.get("ok"):
            return fail(out)
        _emit(args, {"goals": out["goals"], "count": out["count"],
                     "total": out["total"]}, out["reply"])
        return 0
    if action == "progress":
        if not arg:
            _emit(args, {"error": "usage"},
                  "usage: nm goals progress <goal id|#n|title part>")
            return 1
        out = run("progress", ref=arg)
        if not out.get("ok"):
            # Legacy shape: the unknown-goal board text itself.
            text = _unknown_text(arg, out)
            _emit(args, {"progress": text}, text)
            return 0
        _emit(args, {"progress": out["text"]}, out["text"])
        return 0
    if action in ("show", "history"):
        if not arg:
            _emit(args, {"error": "usage"},
                  f"usage: nm goals {action} <goal id|#n|title part>")
            return 1
        out = run(action, ref=arg)
        if not out.get("ok"):
            return fail(out)
        _emit(args, {action: out["reply"],
                     "goal": out["goal"]}, out["reply"])
        return 0
    if action == "classes":
        if arg == "add":
            title = getattr(args, "title", "") or ""
            if not arg2 or not title:
                _emit(args, {"error": "usage"},
                      "usage: nm goals classes add <id> --title <title>")
                return 1
            out = run("define_class", class_id=arg2, title=title)
            if not out.get("ok"):
                return fail(out)
            descriptor = out["class"]
            _emit(args, {"class": descriptor},
                  f"defined goal class {descriptor['title']} "
                  f"(`{descriptor['id']}`)")
            return 0
        if arg == "remove":
            if not arg2:
                _emit(args, {"error": "usage"},
                      "usage: nm goals classes remove <id>")
                return 1
            out = run("remove_class", class_id=arg2)
            if not out.get("ok"):
                return fail(out)
            _emit(args, {"removed": arg2},
                  f"removed goal class `{arg2}`.")
            return 0
        out = run("classes")
        if not out.get("ok"):
            return fail(out)
        _emit(args, {"classes": out["text"]}, out["text"])
        return 0
    if action == "checkin":
        if not arg:
            _emit(args, {"error": "usage"},
                  "usage: nm goals checkin <goal id|#n|title part> "
                  "[--progress <0-100>] [--note <text>]")
            return 1
        progress = None
        raw_progress = getattr(args, "progress", "") or ""
        if raw_progress != "":
            try:
                progress = float(str(raw_progress).rstrip("%"))
            except ValueError:
                _emit(args, {"error": "usage"},
                      f"progress must be a number 0-100, got {raw_progress!r}")
                return 1
            if not 0.0 <= progress <= 100.0:
                _emit(args, {"error": "usage"},
                      f"progress must be 0-100, got {progress}")
                return 1
        out = run("checkin", ref=arg, progress=progress,
                  note=getattr(args, "note", "") or None)
        if not out.get("ok"):
            text = _unknown_text(arg, out)
            _emit(args, {"checkin": text}, text)
            return 0
        _emit(args, {"checkin": out["text"]}, out["text"])
        return 0
    if action == "milestones":
        if not arg:
            _emit(args, {"error": "usage"},
                  "usage: nm goals milestones <goal id|#n|title part>")
            return 1
        out = run("milestones", ref=arg)
        if not out.get("ok"):
            text = _unknown_text(arg, out)
            _emit(args, {"milestones": text}, text)
            return 0
        _emit(args, {"milestones": out["text"]}, out["text"])
        return 0
    if action == "add":
        title = getattr(args, "title", "") or arg
        if not title:
            _emit(args, {"error": "usage"},
                  "usage: nm goals add <title> [--class <class>]")
            return 1
        out = run("add", title=title,
                  goal_class=getattr(args, "goal_class", "") or None)
        if not out.get("ok"):
            return fail(out)
        goal = out["goal"]
        note = " (suggested from the title)" if out["suggested"] else ""
        if out["goal_class"] == "interests" and out["interest_note"]:
            note += f"\n  {out['interest_note']}"
        _emit(args, {"goal": goal, "id": goal["goal_id"]},
              f"created {goal['goal_id']} — {goal['title']} "
              f"[class: {out['goal_class']}]{note}")
        return 0
    if action == "class":
        if not arg or not arg2:
            _emit(args, {"error": "usage"},
                  "usage: nm goals class <goal> <class>")
            return 1
        out = run("class", ref=arg, goal_class=arg2)
        if not out.get("ok"):
            if out.get("candidates") is not None:
                text = _unknown_text(arg, out)
                _emit(args, {"refiled": text}, text)
                return 0
            return fail(out)
        _emit(args, {"refiled": out["text"]}, out["text"])
        return 0
    if action in ("complete", "pause", "resume", "archive",
                  "unarchive", "abandon", "delete"):
        if not arg:
            _emit(args, {"error": "usage"},
                  f"usage: nm goals {action} <goal id|#n|title part>"
                  + (" --confirm" if action == "delete" else ""))
            return 1
        if action == "complete":
            out = run("complete", ref=arg)
        elif action == "delete":
            out = run("delete", ref=arg,
                      confirm=bool(getattr(args, "confirm", False)))
        else:
            out = run("set_status", ref=arg, status={
                "pause": "paused", "resume": "active",
                "archive": "archived", "unarchive": "active",
                "abandon": "abandoned"}[action])
        if not out.get("ok"):
            return fail(out)
        _emit(args, {action: out["reply"], "goal": out["goal"]},
              out["reply"])
        return 0
    _emit(args, {"error": f"unknown action {action!r}"},
          f"unknown goals action: {action}")
    return 1


def _unknown_text(ref: str, out: dict[str, Any]) -> str:
    """Legacy unknown-goal text from the query's candidates."""
    candidates = out.get("candidates") or []
    lines = [f"no single goal matches {ref!r}."]
    if candidates:
        lines.append("active goals:")
        for goal in candidates[:10]:
            lines.append(
                f"  • {goal.get('title')} "
                f"({goal.get('goal_class')}) — "
                f"{goal.get('goal_id')}")
    else:
        lines.append("no active goals yet — /goals add one first.")
    return "\n".join(lines)
