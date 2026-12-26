"""Wave 228 parity composition: ``goals_query``.

The goals organ (per-user goals filed under domain classes, with
measured-or-self-reported progress, briefings, focus ranking,
check-ins, milestones and a department integrity audit) behind one
composed query: status/home/actions/list/board/search/show/
progress/classes/briefing/review/focus/checkins/milestones/due/
history/audit/health reads (paged, creating nothing) and
add/update/complete/checkin/class/define_class/remove_class/
set_status/delete writes (POST-only, so a title or note never
rides a query string).  The brain tool (``goal_class``), the
``nm goals`` CLI and the ``/goals`` chat board delegate to this
same query, legacy shapes kept at those surfaces.

Validation runs before the store is touched; garbage types,
bare-string tag/template char-splits, ``"false"`` truthiness and
falsy-zero laundering (limit 0 widening to every goal, progress 0
or a target_date of 0 read as absent) refuse by name, and a field
that does not belong to an action is named, never silently
ignored.  A missing home/database reads as an empty goals store
and creates nothing (renders run over an in-memory tracker); a
symlinked database file is refused; a corrupt database is named
unavailable and left byte-for-byte untouched, never silently
emptied or read as a fabricated zero; an ambiguous goal prefix
or title part is named as ambiguous, never folded into
not-found; another user's goal is simply not found, and no
caller-sent text, filesystem path or goal content is echoed back
in an error.  Owner-context only, like every goals surface:
rows are scoped to one user id (``owner`` by default).
"""
from __future__ import annotations

import math
import os
import sqlite3
from pathlib import Path
from typing import Any

__all__ = ["GOALS_QUERY_ACTIONS", "goals_is_write",
           "goals_query", "format_goals_query"]

GOALS_QUERY_ACTIONS = (
    "status", "home", "actions", "list", "board", "search",
    "show", "progress", "classes", "briefing", "review",
    "focus", "checkins", "milestones", "due", "history",
    "audit", "health",
    "add", "update", "complete", "checkin", "class",
    "define_class", "remove_class", "set_status", "delete")
_GQ_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "help": "actions", "create": "add",
               "check_in": "checkin", "refile": "class",
               "done": "complete", "remove": "delete"}
_GQ_WRITE_ACTIONS = frozenset((
    "add", "update", "complete", "checkin", "class",
    "define_class", "remove_class", "set_status", "delete"))
_GQ_SOURCE = (
    "Devon goals organ (nomorals.goals — per-user goals filed "
    "by domain class, progress always labelled measured or "
    "self-reported; owner-context only)")
_GQ_REF_ACTIONS = ("show", "progress", "milestones", "history",
                   "update", "complete", "checkin", "class",
                   "set_status", "delete")
_GQ_FIELDS = {
    "query": ("actions", "search"),
    "ref": _GQ_REF_ACTIONS,
    "title": ("add", "update", "define_class"),
    "description": ("add", "update", "define_class"),
    "goal_class": ("list", "board", "add", "class"),
    "class_id": ("define_class", "remove_class"),
    "status": ("list", "set_status"),
    "kind": ("add", "update"),
    "tags": ("add", "update"),
    "priority": ("add", "update"),
    "progress": ("checkin",),
    "note": ("checkin",),
    "notes": ("add", "update"),
    "target_date": ("add", "update"),
    "clear_target_date": ("update",),
    "milestone_templates": ("define_class",),
    "include_archived": ("search",),
    "within_days": ("due",),
    "confirm": ("delete",),
}
_GQ_STR_FIELDS = ("query", "ref", "title", "description",
                  "goal_class", "class_id", "status", "kind",
                  "note", "notes")
_GQ_LIST_FIELDS = ("tags", "milestone_templates")
_GQ_BOOL_FIELDS = ("clear_target_date", "include_archived",
                   "confirm")
_GQ_STATUSES = ("active", "completed", "paused", "abandoned",
                "archived")
_GQ_KINDS = ("outcome", "habit", "project")


def goals_is_write(action: Any) -> bool:
    """True when the action writes the goals store (POST-only)."""
    if not isinstance(action, str):
        return False
    act = action.strip().lower().replace("-", "_")
    return _GQ_ALIASES.get(act, act) in _GQ_WRITE_ACTIONS


def _home_from_context(context: Any) -> str | None:
    settings = getattr(context, "settings", None) if context else None
    candidates = []
    if settings is not None:
        candidates += [getattr(settings, "home_path", None),
                       getattr(settings, "home", None)]
    if context is not None:
        candidates.append(getattr(context, "home", None))
    for home in candidates:
        if isinstance(home, (str, os.PathLike)) \
                and str(home).strip():
            return os.path.expanduser(os.fspath(home).strip())
    return None


def _resolve_home(context: Any, home: Any = None) -> str:
    if isinstance(home, (str, os.PathLike)) and str(home).strip():
        return os.path.expanduser(os.fspath(home).strip())
    from_context = _home_from_context(context)
    if from_context:
        return from_context
    for name in ("NM_HOME", "NOMORALS_HOME"):
        env = (os.environ.get(name) or "").strip()
        if env:
            return os.path.expanduser(env)
    return os.path.expanduser("~/.nomorals")


def _gq_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _GQ_SOURCE, **extra}
    out["reply"] = format_goals_query(out)
    return out


def _gq_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _probe_store(db_path: Path) -> str:
    """``missing`` | ``empty`` (no goals table) | ``ready`` |
    ``corrupt`` — read-only, creates nothing, never repairs."""
    if not db_path.is_file():
        return "missing"
    try:
        conn = sqlite3.connect(
            f"file:{db_path}?mode=ro", uri=True)
        try:
            row = conn.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='table' AND name='goals'").fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return "corrupt"
    return "ready" if row else "empty"


def _resolve_tracker(context: Any, home: Any, tracker: Any,
                     *, write: bool):
    """(tracker, store_state, refusal) — the internal seam for
    surfaces that already hold a tracker/db; endpoint and direct
    callers pass home/context and the database under that home
    is the store.  Reads over a missing/empty store run on an
    in-memory tracker so they create nothing on disk."""
    from . import GoalTracker

    if tracker is not None:
        return tracker, "ready", None
    db = getattr(context, "db", None) if context is not None else None
    if db is not None:
        return GoalTracker(db), "ready", None
    base = Path(_resolve_home(context, home))
    db_path = base / "nomorals.db"
    if db_path.is_symlink():
        return None, "refused", (
            "goals database is a symlink — refused, nothing "
            "read or written through it")
    state = _probe_store(db_path)
    if state == "corrupt":
        return None, state, (
            "goals database is corrupt — named here and left "
            "untouched, never silently emptied")
    if state in ("missing", "empty") and not write:
        from ..storage.db import Database

        return GoalTracker(Database(":memory:")), state, None
    if write and state == "missing":
        try:
            base.mkdir(parents=True, exist_ok=True)
        except OSError:
            return None, state, (
                "goals home is unwritable — named here, "
                "nothing created")
        if db_path.is_symlink():
            return None, "refused", (
                "goals database is a symlink — refused, "
                "nothing read or written through it")
    from ..storage.db import Database

    return GoalTracker(Database(str(db_path))), state, None


def _resolve_ref(tracker: Any, user: str, ref: str):
    """Legacy resolution (exact id, ``#n``, unique prefix, unique
    title part — active list, user-scoped) with ambiguity named:
    (goal, candidates, ambiguous)."""
    from . import surface

    active = surface.run_sync(
        tracker.list_goals(user, status="active"))
    exact = surface.run_sync(tracker.get(ref))
    if exact is not None and exact.user_id == user:
        return exact, [], False
    if ref.startswith("#") and ref[1:].isdigit():
        idx = int(ref[1:]) - 1
        if 0 <= idx < len(active):
            return active[idx], [], False
        return None, active, False
    by_prefix = [g for g in active if g.goal_id.startswith(ref)]
    if len(by_prefix) == 1:
        return by_prefix[0], [], False
    if len(by_prefix) > 1:
        return None, by_prefix, True
    needle = ref.lower()
    by_title = [g for g in active if needle in g.title.lower()]
    if len(by_title) == 1:
        return by_title[0], [], False
    if len(by_title) > 1:
        return None, by_title, True
    return None, active, False


def goals_query(action: str = "status", *, query: Any = "",
                ref: Any = None, title: Any = None,
                description: Any = None, goal_class: Any = None,
                class_id: Any = None, status: Any = None,
                kind: Any = None, tags: Any = None,
                priority: Any = None, progress: Any = None,
                note: Any = None, notes: Any = None,
                target_date: Any = None,
                clear_target_date: Any = None,
                milestone_templates: Any = None,
                include_archived: Any = None,
                within_days: Any = None, confirm: Any = None,
                user_id: Any = None, limit: Any = 20,
                offset: Any = 0, home: Any = None,
                context: Any = None,
                tracker: Any = None) -> dict[str, Any]:
    """Compose the goals organ exactly.  ``limit``/``offset``
    page every list with count/total/has_more and no repeat or
    skip.  Validation runs before the store is touched; reads
    create nothing; add/update/complete/checkin/class/
    define_class/remove_class/set_status/delete are the writes
    (POST-only).  ``tracker``/``context.db`` is the internal
    seam for surfaces that hold the database (brain/chat/CLI);
    endpoint and direct callers pass home/context instead."""
    if action is not None and not isinstance(action, str):
        return _gq_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _GQ_ALIASES.get(raw, raw)
    if action not in GOALS_QUERY_ACTIONS:
        return _gq_err(
            "unknown goals action — "
            + " | ".join(GOALS_QUERY_ACTIONS), action=action)
    for fname, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _gq_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _gq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if home is not None and (not isinstance(
            home, (str, os.PathLike)) or not str(home).strip()):
        return _gq_err("home must be a non-blank path",
                       action=action)
    if user_id is not None and (not isinstance(user_id, str)
                                or not user_id.strip()):
        return _gq_err("user_id must be a non-blank string",
                       action=action)
    user = (user_id or "owner").strip()
    supplied = {"query": query, "ref": ref, "title": title,
                "description": description,
                "goal_class": goal_class, "class_id": class_id,
                "status": status, "kind": kind, "tags": tags,
                "priority": priority, "progress": progress,
                "note": note, "notes": notes,
                "target_date": target_date,
                "clear_target_date": clear_target_date,
                "milestone_templates": milestone_templates,
                "include_archived": include_archived,
                "within_days": within_days, "confirm": confirm}
    for fname, allowed in _GQ_FIELDS.items():
        value = supplied[fname]
        if value is None:
            continue
        if fname in _GQ_STR_FIELDS:
            if not isinstance(value, str):
                return _gq_err(f"{fname} must be a string",
                               action=action)
            if value.strip() and action not in allowed:
                return _gq_err(
                    f"{fname} does not belong to goals {action}",
                    action=action)
        elif fname in _GQ_LIST_FIELDS:
            if isinstance(value, str) or not isinstance(
                    value, (list, tuple)):
                return _gq_err(
                    f"{fname} must be a list of strings, "
                    "not a bare string", action=action)
            if any(not isinstance(v, str) for v in value):
                return _gq_err(
                    f"{fname} must be a list of strings",
                    action=action)
            if action not in allowed:
                return _gq_err(
                    f"{fname} does not belong to goals {action}",
                    action=action)
        elif fname in _GQ_BOOL_FIELDS:
            if not isinstance(value, bool):
                return _gq_err(f"{fname} must be a boolean",
                               action=action)
            if action not in allowed:
                return _gq_err(
                    f"{fname} does not belong to goals {action}",
                    action=action)
        elif fname in ("priority", "within_days"):
            if isinstance(value, bool) \
                    or not isinstance(value, int):
                return _gq_err(f"{fname} must be an integer",
                               action=action)
            if action not in allowed:
                return _gq_err(
                    f"{fname} does not belong to goals {action}",
                    action=action)
        else:  # progress / target_date: numbers, 0 is real
            if isinstance(value, bool) or not isinstance(
                    value, (int, float)) \
                    or not math.isfinite(float(value)):
                return _gq_err(f"{fname} must be a finite number",
                               action=action)
            if action not in allowed:
                return _gq_err(
                    f"{fname} does not belong to goals {action}",
                    action=action)
    query = (query or "").strip()
    ref = (ref or "").strip()
    title = (title or "").strip()
    goal_class = (goal_class or "").strip().lower()
    class_id = (class_id or "").strip().lower()
    status = (status or "").strip().lower()
    kind = (kind or "").strip().lower()
    note = note or ""
    if status:
        allowed_status = _GQ_STATUSES + (
            ("all",) if action == "list" else ())
        if status not in allowed_status:
            return _gq_err(
                "status must be one of "
                + " | ".join(allowed_status), action=action)
    if kind and kind not in _GQ_KINDS:
        return _gq_err(
            "kind must be one of " + " | ".join(_GQ_KINDS),
            action=action)
    if progress is not None and not 0.0 <= float(progress) <= 100.0:
        return _gq_err("progress must be 0-100", action=action)
    if within_days is not None and within_days < 0:
        return _gq_err("within_days must be >= 0", action=action)
    if action == "search" and not query:
        return _gq_err("search needs words", action=action)
    if action in _GQ_REF_ACTIONS and not ref:
        return _gq_err(f"{action} needs a goal ref", action=action)
    if action == "add" and not title:
        return _gq_err("add needs a title", action=action)
    if action == "class" and not goal_class:
        return _gq_err("class needs a goal_class", action=action)
    if action == "set_status" and not status:
        return _gq_err("set_status needs a status", action=action)
    if action == "define_class" and not (class_id and title):
        return _gq_err(
            "define_class needs a class_id and a title",
            action=action)
    if action == "remove_class" and not class_id:
        return _gq_err("remove_class needs a class_id",
                       action=action)
    if action == "delete" and confirm is not True:
        return _gq_err(
            "delete needs confirm=true — it removes the goal "
            "and its children for good", action=action)
    if action == "update" and not any(
            supplied[f] is not None for f in (
                "title", "description", "kind", "tags",
                "priority", "notes", "target_date",
                "clear_target_date")):
        return _gq_err(
            "update needs a field to change (title, "
            "description, kind, tags, priority, notes, "
            "target_date or clear_target_date)", action=action)
    if clear_target_date and target_date is not None:
        return _gq_err(
            "target_date and clear_target_date cannot both "
            "be set", action=action)

    def base(**extra: Any) -> dict[str, Any]:
        out = {"ok": True, "action": action,
               "source": _GQ_SOURCE, **extra}
        out["reply"] = format_goals_query(out)
        return out

    if action == "home":
        base_home = Path(_resolve_home(context, home))
        db_path = base_home / "nomorals.db"
        state = ("refused" if db_path.is_symlink()
                 else _probe_store(db_path))
        return base(home=str(base_home),
                    store_exists=state == "ready",
                    store_state=state, store="nomorals.db")
    if action == "actions":
        needle = query.lower()
        rows = [{"name": act, "write": act in _GQ_WRITE_ACTIONS}
                for act in GOALS_QUERY_ACTIONS if needle in act]
        page, paging = _gq_page(rows, limit, offset)
        return base(catalogue=page, post_only=sorted(
            _GQ_WRITE_ACTIONS), **paging)

    try:
        from . import surface
        from .classes import GoalClassError, get_class_for

        run = surface.run_sync
        trk, store_state, refusal = _resolve_tracker(
            context, home, tracker,
            write=action in _GQ_WRITE_ACTIONS)
        if refusal:
            kind_err = ("refused" if store_state == "refused"
                        else "unavailable")
            return _gq_err(refusal, kind=kind_err, action=action)
        ready = store_state == "ready"

        def goal_rows(goals: list) -> list[dict[str, Any]]:
            return [g.to_dict() for g in goals]

        def resolve_or_error():
            goal, candidates, ambiguous = _resolve_ref(
                trk, user, ref)
            if goal is not None:
                return goal, None
            extra = {"candidates": goal_rows(candidates),
                     "goal": None}
            if ambiguous:
                return None, _gq_err(
                    f"ambiguous goal ref — {len(candidates)} "
                    "goals match; use the full goal id",
                    kind="refused", action=action,
                    ambiguous=True, matches=len(candidates),
                    **extra)
            return None, _gq_err(
                "no single goal matches — /goals lists them, "
                "use the full goal id",
                kind="not_found", action=action, **extra)

        if action == "status":
            stats = run(trk.stats(user))
            return base(status=stats, stats=stats,
                        total_goals=stats.get("total", 0),
                        ready=ready, store_state=store_state)
        if action in ("list", "board"):
            wanted_status = status or "active"
            goals = run(trk.list_goals(
                user,
                status=(None if wanted_status == "all"
                        else wanted_status),
                goal_class=goal_class or None))
            page, paging = _gq_page(goal_rows(goals),
                                    limit, offset)
            extra: dict[str, Any] = {}
            if action == "board":
                extra["text"] = surface.render_class_board(
                    trk, user, only_class=goal_class or None)
                extra["stats"] = run(trk.stats(user))
            return base(goals=page, rows=page,
                        status_filter=wanted_status,
                        goal_class=goal_class or None,
                        ready=ready, **extra, **paging)
        if action == "search":
            found = run(trk.search_goals(
                user, query, limit=100_000,
                include_archived=bool(include_archived)))
            page, paging = _gq_page(goal_rows(found),
                                    limit, offset)
            return base(goals=page, rows=page, ready=ready,
                        **paging)
        if action == "classes":
            rows = [c.to_dict() for c in trk.list_all_classes()]
            page, paging = _gq_page(rows, limit, offset)
            return base(classes=page, rows=page,
                        text=surface.render_classes(trk),
                        ready=ready, **paging)
        if action == "briefing":
            return base(text=surface.render_briefing(trk, user),
                        ready=ready)
        if action == "review":
            review = run(trk.weekly_review(user))
            return base(
                text=surface.render_review(trk, user),
                review={k: (len(v) if isinstance(v, list) else v)
                        for k, v in review.items()
                        if k != "suggested_actions"},
                suggested_actions=review.get(
                    "suggested_actions") or [],
                ready=ready)
        if action == "focus":
            focus = run(trk.today_focus(user, limit=None))
            rows = [{"goal": e["goal"].to_dict(),
                     "score": e["score"]} for e in focus]
            page, paging = _gq_page(rows, limit, offset)
            return base(focus=page, rows=page,
                        text=surface.render_focus(trk, user),
                        ready=ready, **paging)
        if action == "checkins":
            due = run(trk.class_checkins_due(user))
            page, paging = _gq_page(list(due), limit, offset)
            return base(due=page, rows=page,
                        text=surface.render_checkins_due(trk, user),
                        ready=ready, **paging)
        if action == "due":
            buckets = run(trk.due_goals(
                user, within_days=within_days
                if within_days is not None else 7))
            rows = ([{"bucket": "overdue", **g.to_dict()}
                     for g in buckets["overdue"]]
                    + [{"bucket": "due_soon", **g.to_dict()}
                       for g in buckets["due_soon"]])
            page, paging = _gq_page(rows, limit, offset)
            return base(due=page, rows=page,
                        overdue=len(buckets["overdue"]),
                        due_soon=len(buckets["due_soon"]),
                        ready=ready, **paging)
        if action == "audit":
            from .department import integrity_audit

            audit = integrity_audit(trk.db)
            return base(audit=audit, ready=ready,
                        degraded=not audit.get("ok", True))
        if action == "health":
            from .department import goals_health

            report = goals_health(trk.db, user_id=user)
            health = {"status": report.get("status"),
                      "store": report.get("store"),
                      "lanes": report.get("lanes")}
            return base(health=health,
                        status_text=report.get("status"),
                        ready=ready)
        if action == "add":
            goal, filed, suggested = surface.create_goal_filed(
                trk, user, title, goal_class or None)
            updates: dict[str, Any] = {}
            if description is not None:
                updates["description"] = description
            if kind:
                updates["kind"] = kind
            if tags is not None:
                updates["tags"] = list(tags)
            if priority is not None:
                updates["priority"] = priority
            if notes is not None:
                updates["notes"] = notes
            if target_date is not None:
                updates["target_date"] = float(target_date)
            if updates:
                goal = run(trk.update(goal.goal_id, **updates))
            descriptor = get_class_for(trk.db, filed)
            milestones = run(trk.list_milestones(goal.goal_id))
            return base(
                goal=goal.to_dict(), id=goal.goal_id,
                goal_class=filed, class_title=descriptor.title,
                suggested=suggested,
                milestones=[m.title for m in milestones],
                interest_note=surface.interest_watch_note(
                    trk, goal) if filed == "interests" else "")
        if action == "define_class":
            descriptor = trk.define_class(
                class_id, title, description or "",
                milestone_templates=list(
                    milestone_templates or ()))
            return base(**{"class": descriptor.to_dict()},
                        class_id=descriptor.id)
        if action == "remove_class":
            trk.remove_class(class_id)
            return base(removed=class_id, class_id=class_id)

        if action == "class":
            # Legacy refile order: the class is validated before
            # the goal ref is resolved.
            get_class_for(trk.db, goal_class)
        goal, error = resolve_or_error()
        if error is not None:
            return error
        if action == "show":
            reading = run(trk.measured_progress(goal.goal_id))
            return base(goal=goal.to_dict(),
                        reading=reading.to_dict())
        if action == "progress":
            reading = run(trk.measured_progress(goal.goal_id))
            return base(
                goal=goal.to_dict(), reading=reading.to_dict(),
                text=surface.render_goal_progress(
                    trk, user, goal.goal_id))
        if action == "milestones":
            rows = [m.to_dict() for m in run(
                trk.list_milestones(goal.goal_id))]
            page, paging = _gq_page(rows, limit, offset)
            return base(goal=goal.to_dict(), milestones=page,
                        rows=page,
                        text=surface.render_milestones(
                            trk, user, goal.goal_id), **paging)
        if action == "history":
            rows = [e.to_dict() for e in run(
                trk.progress_history(goal.goal_id,
                                     limit=100_000))]
            page, paging = _gq_page(rows, limit, offset)
            return base(goal=goal.to_dict(), history=page,
                        rows=page, **paging)
        if action == "update":
            updates = {}
            if supplied["title"] is not None:
                if not title:
                    return _gq_err(
                        "update title must not be blank",
                        action=action)
                updates["title"] = title
            if description is not None:
                updates["description"] = description
            if kind:
                updates["kind"] = kind
            if tags is not None:
                updates["tags"] = list(tags)
            if priority is not None:
                updates["priority"] = priority
            if notes is not None:
                updates["notes"] = notes
            if target_date is not None:
                updates["target_date"] = float(target_date)
            updated = run(trk.update(
                goal.goal_id,
                clear_target_date=bool(clear_target_date),
                **updates))
            return base(goal=updated.to_dict(),
                        id=updated.goal_id)
        if action == "complete":
            run(trk.complete(goal.goal_id))
            done = run(trk.get(goal.goal_id)) or goal
            return base(goal=done.to_dict(), id=done.goal_id)
        if action == "checkin":
            text = surface.check_in_goal(
                trk, user, goal.goal_id,
                progress=(float(progress)
                          if progress is not None else None),
                note=note)
            fresh = run(trk.get(goal.goal_id)) or goal
            return base(goal=fresh.to_dict(), id=fresh.goal_id,
                        text=text)
        if action == "class":
            text = surface.refile_goal(
                trk, user, goal.goal_id, goal_class)
            fresh = run(trk.get(goal.goal_id)) or goal
            return base(goal=fresh.to_dict(), id=fresh.goal_id,
                        goal_class=fresh.goal_class, text=text)
        if action == "set_status":
            updated = run(trk.set_status(goal.goal_id, status))
            return base(goal=updated.to_dict(),
                        id=updated.goal_id,
                        status_value=updated.status)
        if action == "delete":
            removed = run(trk.delete(goal.goal_id))
            if not removed:
                return _gq_err(
                    "no single goal matches — /goals lists "
                    "them, use the full goal id",
                    kind="not_found", action=action, goal=None)
            return base(deleted=goal.goal_id, id=goal.goal_id,
                        goal=goal.to_dict())
    except GoalClassError as exc:
        return _gq_err(_sanitize_class_error(str(exc)),
                       kind="refused", action=action)
    except KeyError:
        return _gq_err(
            "no single goal matches — /goals lists them, "
            "use the full goal id",
            kind="not_found", action=action, goal=None)
    except ValueError as exc:
        return _gq_err(_sanitize_value_error(str(exc)),
                       kind="refused", action=action)
    except (sqlite3.Error, OSError):
        return _gq_err(
            "goals database is damaged or unwritable — named "
            "here, never silently emptied",
            kind="unavailable", action=action)
    except Exception:  # noqa: BLE001 - honest report, no echo
        return _gq_err("goals failed", kind="upstream",
                       action=action)
    return _gq_err("goals failed", kind="upstream", action=action)


def _sanitize_class_error(message: str) -> str:
    """Class refusals in words, caller text never echoed."""
    if "unknown goal class" in message:
        known = message.split("known classes:", 1)[-1].strip()
        known = known.rstrip(")").strip()
        return ("unknown goal class"
                + (f" — known classes: {known}" if known
                   and "'" not in known else
                   " — /goals classes lists them"))
    if "built in" in message and "shadow" in message:
        return ("that goal class is built in — custom classes "
                "cannot shadow a built-in id")
    if "built in" in message:
        return "that goal class is built in — it cannot be removed"
    if "in use" in message:
        return ("that goal class is in use — re-file its goals "
                "first (/goals class <goal> <class>)")
    if "invalid goal class id" in message:
        return ("invalid goal class id — use a lowercase slug "
                "starting with a letter, e.g. 'gardening'")
    if "needs a title" in message:
        return "a goal class needs a title"
    if "must be a string" in message:
        return "goal class id must be a string"
    return "goals refused that class — /goals classes lists them"


def _sanitize_value_error(message: str) -> str:
    if "title must not be empty" in message:
        return "a goal needs a title"
    if "unknown goal kind" in message:
        return "kind must be one of " + " | ".join(_GQ_KINDS)
    if "unknown status" in message:
        return "status must be one of " + " | ".join(_GQ_STATUSES)
    if "must be a string" in message or "must be a list" in message \
            or "must be an integer" in message \
            or "must be a boolean" in message \
            or "must be finite" in message \
            or "must not be blank" in message:
        return message.split(" (")[0]
    return "goals refused that — /goals actions lists the verbs"


_USAGE = [
    "status · list [class] · board · search <words> · show <goal>",
    "progress <goal> · classes · briefing · review · focus",
    "checkins · milestones <goal> · due · history <goal> · audit · health",
    "add <title> [in <class>] · update <goal> · complete <goal>",
    "checkin <goal> [progress] [note] · class <goal> <class>",
    "define_class <id> <title> · remove_class <id> · "
    "set_status <goal> <status> · delete <goal> confirm",
]


def format_goals_query(out: dict[str, Any]) -> str:
    """Plain-words reply for chat/CLI/brain surfaces."""
    if not isinstance(out, dict):
        return "goals: no result"
    if not out.get("ok"):
        return f"🧭 goals: {out.get('error') or 'goals failed'}"
    action = out.get("action", "")
    if action == "status":
        stats = out.get("stats") or {}
        by_status = stats.get("by_status") or {}
        parts = [f"{k}: {v}" for k, v in by_status.items() if v]
        text = (f"🧭 Goals — {stats.get('total', 0)} on file"
                + (f" ({', '.join(parts)})" if parts
                   else " — none yet, /goals add one"))
        if not out.get("ready"):
            text += "\n  (no goals store yet — reads create nothing)"
        return text
    if action == "home":
        return f"goals home: {out.get('home')}"
    if action == "actions":
        names = ", ".join(r["name"]
                          for r in out.get("catalogue", []))
        return ("🧭 goals verbs:\n  " + "\n  ".join(_USAGE)
                + f"\nactions ({out.get('count', 0)} of "
                f"{out.get('total', 0)}): {names}")
    if action in ("board", "briefing", "review", "focus",
                  "checkins", "classes"):
        return str(out.get("text") or "goals: done")
    if action in ("list", "search", "due"):
        rows = out.get("rows", [])
        if not rows:
            return ("🧭 no goals match — /goals add one first"
                    if action != "due" else
                    "🧭 nothing overdue or due soon")
        lines = [f"🧭 {out.get('total', len(rows))} goal(s):"]
        for row in rows:
            bucket = row.get("bucket")
            mark = ("⛔ " if bucket == "overdue"
                    else "⏰ " if bucket == "due_soon" else "• ")
            lines.append(
                f"  {mark}{row.get('title')} — "
                f"{row.get('progress', 0):.0f}% · "
                f"{row.get('goal_class')} · {row.get('status')}"
                f" · {row.get('goal_id')}")
        if out.get("has_more"):
            lines.append("  … more — page with limit/offset")
        return "\n".join(lines)
    if action in ("show", "progress", "milestones"):
        if out.get("text"):
            return str(out["text"])
        goal = out.get("goal") or {}
        reading = out.get("reading") or {}
        percent = reading.get("percent")
        shown = (f"{percent:.0f}% ({reading.get('basis')})"
                 if percent is not None else "not measured yet")
        return (f"**{goal.get('title')}** — {shown} · "
                f"{goal.get('goal_class')} · "
                f"{goal.get('status')}\n  goal id: "
                f"{goal.get('goal_id')}")
    if action == "history":
        rows = out.get("rows", [])
        if not rows:
            return "no progress history yet for that goal"
        lines = ["progress history:"]
        lines += [f"  {r.get('progress', 0):.0f}% — "
                  f"{r.get('note')}" for r in rows]
        return "\n".join(lines)
    if action == "audit":
        audit = out.get("audit") or {}
        return ("🧭 goals audit: clean" if audit.get("ok")
                else "🧭 goals audit: degraded — "
                + ", ".join(
                    f"{k}={v}" for k, v in audit.items()
                    if k not in ("ok", "orphans") and v)
                + (" orphans present" if any(
                    (audit.get("orphans") or {}).values())
                   else ""))
    if action == "health":
        return f"🧭 goals health: {out.get('status_text') or 'ok'}"
    if action == "add":
        goal = out.get("goal") or {}
        note = (" — filed from the title; "
                f"/goals class {goal.get('goal_id')} <class> "
                "moves it" if out.get("suggested") else "")
        text = (f"filed **{goal.get('title')}** under "
                f"{out.get('class_title')} "
                f"(`{out.get('goal_class')}`){note}\n"
                f"  goal id: {goal.get('goal_id')}")
        if out.get("interest_note"):
            text += f"\n  {out['interest_note']}"
        return text
    if action == "update":
        goal = out.get("goal") or {}
        return (f"updated **{goal.get('title')}** "
                f"({goal.get('goal_id')})")
    if action == "complete":
        goal = out.get("goal") or {}
        return f"✅ completed **{goal.get('title')}**"
    if action in ("checkin", "class"):
        return str(out.get("text") or "goals: done")
    if action == "define_class":
        descriptor = out.get("class") or {}
        return (f"defined goal class **{descriptor.get('title')}** "
                f"(`{descriptor.get('id')}`)")
    if action == "remove_class":
        return f"removed goal class `{out.get('class_id')}`."
    if action == "set_status":
        goal = out.get("goal") or {}
        return (f"**{goal.get('title')}** is now "
                f"{out.get('status_value')}")
    if action == "delete":
        goal = out.get("goal") or {}
        return f"deleted **{goal.get('title')}** for good"
    return "goals: done"
