"""goal_class — the brain's tool over the user goal-class store.

The user-goal tracker (:mod:`nomorals.goals`) files every goal under a
domain class — careers, productivity, finance, interests, health,
learning, build, relationships, trading, general — plus any custom
class the owner defined as data (see ``GoalTracker.define_class``).
This tool is the brain's handle on that store: create a goal filed
under a class, list the board by class, read one goal's progress
(measured or self-reported, always labelled), check in on a goal,
complete one, list/define/remove classes, and see which classes are
due a check-in under their own cadence.

Wave 228: every verb delegates to the one composed
``goals_query`` over the same tracker the chat ``/goals`` board
and the ``nm goals`` CLI use; legacy result shapes are rebuilt
at this surface.  Garbage types refuse by name (a non-string
action, a non-numeric limit/progress) instead of crashing or
silently defaulting.

This is the USER goal store — not the finance savings goals behind
``/goal``, and not the agent ``goal`` tool's multi-step objectives
(``agents/goals.py`` keeps its own ``agent_goals`` table).  Rows live
under the ``owner`` user id, the same id the chat ``/goals`` surface
and the ``nm goals`` CLI use, so all three surfaces read one state.

A goal with no progress says so: ``progress`` returns the class
reading with its basis (``measured`` with the provider's source, or
``self-reported``), and ``checkins`` names classes whose cadence has
lapsed instead of inventing activity.  No database attached means
an honest ``ok: False`` error, never an empty board.
"""

from __future__ import annotations

from typing import Any

__all__ = ["register"]


def _tracker(context: Any) -> Any:
    """The GoalTracker over the registry context's db, or None."""
    from ..goals import GoalTracker

    db = getattr(context, "db", None) if context is not None else None
    if db is None:
        return None
    return GoalTracker(db)


def _no_db() -> dict[str, Any]:
    return {"ok": False,
            "error": "no database attached — goals live in the database"}


def _split_list(value: Any) -> list[str] | None:
    """A tool argument as a string list: list passthrough (items
    must be strings), comma-split string; anything else is None
    (refused by name at the surface, never str()-coerced)."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        if any(not isinstance(v, str) for v in value):
            return None
        return [v.strip() for v in value if v.strip()]
    if isinstance(value, str):
        return [part.strip() for part in value.split(",")
                if part.strip()]
    return None


def _unknown_text(ref: Any, out: dict[str, Any]) -> str:
    """Legacy unknown-goal text, rebuilt from the query's
    candidate rows (the brain surface may echo the owner's own
    ref; the query error itself never does)."""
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


def register(registry: Any) -> None:
    """Attach the ``goal_class`` tool."""
    context = registry.context

    @registry.register(
        "goal_class",
        description=(
            "The owner's goals, filed by class (careers, productivity, "
            "finance, interests, health, learning, build, relationships, "
            "trading, general, plus any custom class defined with "
            "define_class). action=create makes a goal filed under a "
            "class (title + goal_class; empty goal_class files from the "
            "title when it names a class, else general; the class's "
            "starter milestones are seeded as real milestone rows). "
            "action=list|board shows goals grouped by class with "
            "per-class rollups. action=classes lists every class. "
            "action=define_class defines a custom class as data "
            "(class_id slug + title + description + milestone_templates). "
            "action=remove_class removes an unused custom class. "
            "action=progress reports one goal's class reading + pace "
            "(ref = goal id, #n, or title part; progress is always "
            "labelled measured or self-reported). action=checkin records "
            "a check-in on a goal (progress optional, note optional). "
            "action=checkins lists classes whose check-in cadence has "
            "lapsed. action=milestones lists one goal's milestones. "
            "action=complete completes a goal. action=class re-files a "
            "goal under another class. Wave 228 parity verbs: "
            "status|actions|search|show|briefing|review|focus|due|"
            "history|audit|health reads and update|set_status|delete "
            "(delete needs confirm) writes — the same goals_query "
            "behind /goals, nm goals and /v1/devon/goals."
        ),
        capability="mem.write",
        parameters={
            "action": "str — create|list|board|classes|define_class|remove_class|progress|checkin|checkins|milestones|complete|class|status|actions|search|show|briefing|review|focus|due|history|audit|health|update|set_status|delete",
            "title": "str — goal title (create/update) or class title (define_class)",
            "goal_class": "str — class id to file under (create/class/list)",
            "ref": "str — goal id, #n, or title part (progress/checkin/milestones/complete/class/show/history/update/set_status/delete)",
            "progress": "str — progress percent 0-100 (checkin)",
            "note": "str — check-in note (checkin)",
            "class_id": "str — class slug (define_class/remove_class)",
            "description": "str — class description (define_class) or goal description (create/update)",
            "milestone_templates": "str — comma-separated starter milestones (define_class)",
            "limit": "int — max goals listed (list, default 20)",
            "query": "str — search words (search/actions)",
            "status": "str — status filter (list) or new status (set_status)",
            "confirm": "bool — required true for delete",
        },
    )
    def goal_class(
        action: str = "board",
        *,
        title: str = "",
        goal_class: str = "",
        ref: str = "",
        progress: str = "",
        note: str = "",
        class_id: str = "",
        description: str = "",
        milestone_templates: str = "",
        limit: str = "20",
        query: str = "",
        status: str = "",
        confirm: Any = None,
    ) -> dict[str, Any]:
        from ..goals.query import goals_query

        tracker = _tracker(context)
        if tracker is None:
            return _no_db()
        if action is not None and not isinstance(action, str):
            return {"ok": False, "error": "action must be a string"}
        verb = (action or "board").strip().lower().replace("-", "_")
        if isinstance(limit, bool):
            return {"ok": False, "error": "limit must be an integer"}
        try:
            n = int(limit) if limit not in (None, "") else 20
        except (TypeError, ValueError):
            return {"ok": False, "error": "limit must be an integer"}
        if isinstance(limit, str) and limit.strip() \
                and str(n) != limit.strip().lstrip("+"):
            return {"ok": False, "error": "limit must be an integer"}

        def run(qaction: str, **fields: Any) -> dict[str, Any]:
            return goals_query(qaction, tracker=tracker,
                               limit=1_000_000, **fields)

        def failed(out: dict[str, Any]) -> dict[str, Any]:
            return {"ok": False,
                    "error": str(out.get("error") or "goals failed")}

        if verb in ("create", "add"):
            if title is not None and not isinstance(title, str):
                return {"ok": False, "error": "title must be a string"}
            if not (title or "").strip():
                return {"ok": False, "error": "create needs a title"}
            out = run("add", title=title,
                      goal_class=goal_class or None,
                      description=description or None)
            if not out.get("ok"):
                return failed(out)
            return {"ok": True, "action": "create",
                    "goal": out["goal"],
                    "goal_class": out["goal_class"],
                    "suggested": out["suggested"],
                    "milestones": out["milestones"]}

        if verb in ("list", "board"):
            out = goals_query("board", tracker=tracker,
                              limit=max(1, n),
                              goal_class=goal_class or None)
            if not out.get("ok"):
                return failed(out)
            return {"ok": True, "action": "board",
                    "board": out["text"], "stats": out["stats"],
                    "goals": out["goals"]}

        if verb == "classes":
            out = run("classes")
            if not out.get("ok"):
                return failed(out)
            return {"ok": True, "action": "classes",
                    "classes": out["classes"]}

        if verb == "define_class":
            if class_id is not None \
                    and not isinstance(class_id, str):
                return {"ok": False,
                        "error": "class_id must be a string"}
            if not (class_id or "").strip():
                return {"ok": False,
                        "error": "define_class needs a class_id slug"}
            if title is not None and not isinstance(title, str):
                return {"ok": False, "error": "title must be a string"}
            if not (title or "").strip():
                return {"ok": False,
                        "error": "define_class needs a title"}
            templates = _split_list(milestone_templates)
            if templates is None:
                return {"ok": False, "error":
                        "milestone_templates must be a "
                        "comma-separated string or a list of strings"}
            out = run("define_class", class_id=class_id,
                      title=title,
                      description=description or None,
                      milestone_templates=templates)
            if not out.get("ok"):
                return failed(out)
            return {"ok": True, "action": "define_class",
                    "class": out["class"]}

        if verb == "remove_class":
            if class_id is not None \
                    and not isinstance(class_id, str):
                return {"ok": False,
                        "error": "class_id must be a string"}
            if not (class_id or "").strip():
                return {"ok": False,
                        "error": "remove_class needs a class_id"}
            out = run("remove_class", class_id=class_id)
            if not out.get("ok"):
                return failed(out)
            return {"ok": True, "action": "remove_class",
                    "class_id": class_id}

        if verb in ("progress", "checkin", "milestones",
                    "complete", "class", "show", "history",
                    "update", "set_status", "delete"):
            if ref is not None and not isinstance(ref, str):
                return {"ok": False, "error": "ref must be a string"}
            if not (ref or "").strip():
                return {"ok": False,
                        "error": f"{verb} needs a goal ref"}
            if verb == "progress":
                out = run("progress", ref=ref)
                if not out.get("ok"):
                    return {"ok": False,
                            "error": _unknown_text(ref, out)
                            if out.get("error_kind") in (
                                "not_found", "refused")
                            else str(out.get("error"))}
                return {"ok": True, "action": "progress",
                        "goal": out["goal"],
                        "reading": out["reading"],
                        "text": out["text"]}
            if verb == "checkin":
                value: float | None = None
                if progress is not None and not (
                        isinstance(progress, str)
                        and not progress.strip()):
                    if isinstance(progress, bool):
                        return {"ok": False, "error":
                                "progress must be a number 0-100"}
                    try:
                        value = float(
                            str(progress).strip().rstrip("%"))
                    except ValueError:
                        return {"ok": False, "error":
                                "progress must be a number 0-100"}
                    # Legacy brain shape: out-of-range clamps at
                    # this surface; the query itself refuses.
                    value = max(0.0, min(100.0, value))
                out = run("checkin", ref=ref, progress=value,
                          note=note or None)
                if not out.get("ok"):
                    return {"ok": False,
                            "error": _unknown_text(ref, out)
                            if out.get("error_kind") in (
                                "not_found", "refused")
                            else str(out.get("error"))}
                return {"ok": True, "action": "checkin",
                        "text": out["text"]}
            if verb == "milestones":
                out = run("milestones", ref=ref)
                if not out.get("ok"):
                    return {"ok": False,
                            "error": _unknown_text(ref, out)
                            if out.get("error_kind") in (
                                "not_found", "refused")
                            else str(out.get("error"))}
                return {"ok": True, "action": "milestones",
                        "goal": out["goal"],
                        "milestones": out["milestones"],
                        "text": out["text"]}
            if verb == "complete":
                out = run("complete", ref=ref)
                if not out.get("ok"):
                    if out.get("error_kind") in (
                            "not_found", "refused"):
                        return {"ok": False, "error":
                                f"no single goal matches {ref!r}"}
                    return failed(out)
                return {"ok": True, "action": "complete",
                        "goal": out["goal"]}
            if verb == "class":
                if goal_class is not None and not isinstance(
                        goal_class, str):
                    return {"ok": False, "error":
                            "goal_class must be a string"}
                if not (goal_class or "").strip():
                    return {"ok": False, "error":
                            "class needs a goal ref and a goal_class"}
                out = run("class", ref=ref, goal_class=goal_class)
                if not out.get("ok"):
                    if out.get("error_kind") in (
                            "not_found",) and out.get("candidates") \
                            is not None:
                        return {"ok": False,
                                "error": _unknown_text(ref, out)}
                    return failed(out)
                return {"ok": True, "action": "class",
                        "text": out["text"]}
            if verb == "show":
                out = run("show", ref=ref)
                if not out.get("ok"):
                    return failed(out)
                return {"ok": True, "action": "show",
                        "goal": out["goal"],
                        "reading": out["reading"],
                        "reply": out["reply"]}
            if verb == "history":
                out = run("history", ref=ref)
                if not out.get("ok"):
                    return failed(out)
                return {"ok": True, "action": "history",
                        "goal": out["goal"],
                        "history": out["history"],
                        "reply": out["reply"]}
            if verb == "update":
                out = run("update", ref=ref,
                          title=title or None,
                          description=description or None)
                if not out.get("ok"):
                    return failed(out)
                return {"ok": True, "action": "update",
                        "goal": out["goal"], "reply": out["reply"]}
            if verb == "set_status":
                out = run("set_status", ref=ref,
                          status=status or None)
                if not out.get("ok"):
                    return failed(out)
                return {"ok": True, "action": "set_status",
                        "goal": out["goal"], "reply": out["reply"]}
            out = run("delete", ref=ref, confirm=confirm)
            if not out.get("ok"):
                return failed(out)
            return {"ok": True, "action": "delete",
                    "deleted": out["deleted"],
                    "reply": out["reply"]}

        if verb == "checkins":
            out = run("checkins")
            if not out.get("ok"):
                return failed(out)
            return {"ok": True, "action": "checkins",
                    "due": out["due"], "text": out["text"]}

        if verb in ("status", "actions", "search", "briefing",
                    "review", "focus", "due", "audit", "health"):
            fields: dict[str, Any] = {}
            if verb in ("search", "actions"):
                fields["query"] = query
            out = run(verb, **fields)
            if not out.get("ok"):
                return failed(out)
            return {"ok": True, "action": verb,
                    **{k: out[k] for k in (
                        "stats", "catalogue", "goals", "text",
                        "focus", "due", "audit", "health",
                        "reply", "count", "total", "has_more")
                       if k in out}}

        return {"ok": False,
                "error": f"unknown goal_class action {verb!r}"}
