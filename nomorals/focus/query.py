"""Wave 222 parity composition: ``focus_query``.

The focus organ (deep-work sessions over ``<home>/data/focus.json``
— pauses subtracted, interruptions counted, nothing estimated;
today/week/month reviews over the same ledger) behind one composed
query: status/home/actions/sessions/session/today/week/month reads
(paged, creating nothing) and start/pause/resume/stop/interrupt/
attach writes (POST-only, so a session label or note never rides a
query string).  The brain tool, ``nm focus`` CLI and ``/focus``
chat verb delegate to this same query, legacy plain-words shapes
kept; focus mixes themselves stay on the ``focus_mix`` tool /
``/focus mix`` — ``attach`` only links a mix to a session.

Validation runs before the store is touched; garbage types, a
bare-string field, ``"false"`` truthiness and falsy-zero laundering
(limit 0 widening to every session) all refuse by name, and a field
that does not belong to an action is named, never silently ignored.
A corrupt store is named in status and quarantined by name on the
next save, never silently emptied; garbage rows are dropped and
counted; a symlinked store is refused; no filesystem path is echoed
outside the explicit ``home`` read, and a label/note the caller sent
is never echoed back in an error.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .service import FocusService
from .sessions import format_duration

__all__ = ["FOCUS_QUERY_ACTIONS", "focus_is_write", "focus_query",
           "format_focus_query"]

FOCUS_QUERY_ACTIONS = (
    "status", "home", "actions", "sessions", "session", "today",
    "week", "month", "start", "pause", "resume", "stop",
    "interrupt", "attach")
_FQ_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "list": "sessions", "show": "session",
               "attach_mix": "attach", "help": "actions"}
_FQ_WRITE_ACTIONS = frozenset((
    "start", "pause", "resume", "stop", "interrupt", "attach"))
_FQ_SOURCE = (
    "Devon focus organ (nomorals.focus — deep-work session ledger "
    "under data/focus.json, pauses subtracted and interruptions "
    "counted, nothing estimated; provenance the owner's own "
    "sessions)")
# Field relevance: a field outside its actions is refused by name.
_FQ_FIELDS = {
    "query": ("actions", "sessions", "today"),
    "label": ("start",),
    "note": ("stop", "interrupt"),
    "mix_id": ("start", "attach"),
    "mix_title": ("start", "attach"),
    "session_id": ("session", "pause", "resume", "stop",
                   "interrupt", "attach"),
}
_FQ_TEXT_FIELDS = ("query", "label", "note", "mix_id", "mix_title",
                   "session_id")


def focus_is_write(action: Any) -> bool:
    """True when the action writes the ledger (POST-only)."""
    if not isinstance(action, str):
        return False
    act = action.strip().lower().replace("-", "_")
    return _FQ_ALIASES.get(act, act) in _FQ_WRITE_ACTIONS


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
    """Explicit home, then the context's, then a non-blank
    NM_HOME, then the legacy NOMORALS_HOME (honoured so existing
    sessions are not orphaned), then ~/.nomorals — never the cwd
    (a blank NM_HOME used to be able to resolve relative)."""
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


def _fq_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _FQ_SOURCE, **extra}
    out["reply"] = format_focus_query(out)
    return out


def _fq_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _session_row(session: Any) -> dict[str, Any]:
    row = session.to_dict()
    row["elapsed_seconds"] = session.elapsed()
    return row


def focus_query(action: str = "status", *, query: Any = "",
                label: Any = None, note: Any = None,
                mix_id: Any = None, mix_title: Any = None,
                session_id: Any = None, limit: Any = 20,
                offset: Any = 0, home: Any = None,
                context: Any = None,
                service: Any = None) -> dict[str, Any]:
    """Compose the focus organ exactly.  ``limit``/``offset`` page
    every list with count/total/has_more and no repeat or skip.
    Validation runs before the store is touched; reads create
    nothing; start/pause/resume/stop/interrupt/attach are the
    writes (POST-only).  ``service`` is the internal seam for a
    caller that already holds a FocusService (chat handler with
    an injected timer); surfaces pass home/context instead."""
    if action is not None and not isinstance(action, str):
        return _fq_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _FQ_ALIASES.get(raw, raw)
    if action not in FOCUS_QUERY_ACTIONS:
        return _fq_err(
            "unknown focus action — "
            + " | ".join(FOCUS_QUERY_ACTIONS), action=action)
    for fname, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _fq_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        # limit 0 refuses; it never widens to every session.
        return _fq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if home is not None and (not isinstance(
            home, (str, os.PathLike)) or not str(home).strip()):
        return _fq_err("home must be a non-blank path", action=action)
    supplied = {"query": query, "label": label, "note": note,
                "mix_id": mix_id, "mix_title": mix_title,
                "session_id": session_id}
    for fname in _FQ_TEXT_FIELDS:
        value = supplied[fname]
        if value is None:
            continue
        if not isinstance(value, str):
            return _fq_err(f"{fname} must be a string",
                           action=action)
        if value.strip() and action not in _FQ_FIELDS[fname]:
            return _fq_err(
                f"{fname} does not belong to focus {action}",
                action=action)
    query = (query or "").strip()
    label = (label or "").strip()
    note = (note or "").strip()
    mix_id = (mix_id or "").strip()
    mix_title = (mix_title or "").strip()
    session_id = (session_id or "").strip()
    if action == "session" and not session_id:
        return _fq_err("session needs a session_id", action=action)
    if action == "attach" and not mix_id:
        return _fq_err("attach needs a mix_id", action=action)
    if mix_title and not mix_id:
        return _fq_err("mix_title needs a mix_id", action=action)
    resolved_home = _resolve_home(context, home)
    needle = query.lower()

    def base(**extra: Any) -> dict[str, Any]:
        out = {"ok": True, "action": action,
               "source": _FQ_SOURCE, **extra}
        out["reply"] = format_focus_query(out)
        return out

    try:
        if action == "home":
            store = Path(resolved_home) / "data" / "focus.json"
            return base(
                home=resolved_home,
                home_exists=Path(resolved_home).is_dir(),
                store_name="data/focus.json",
                store_exists=store.is_file())
        if action == "actions":
            rows = [{"name": act,
                     "write": act in _FQ_WRITE_ACTIONS}
                    for act in FOCUS_QUERY_ACTIONS
                    if needle in act]
            page, paging = _fq_page(rows, limit, offset)
            return base(catalogue=page, post_only=sorted(
                _FQ_WRITE_ACTIONS), **paging)
        svc = service if service is not None else FocusService(
            home=resolved_home)
        timer = svc.timer
        store_state = {
            "store_corrupt": bool(timer.store_corrupt),
            "dropped_rows": int(timer.dropped_rows),
            "quarantined": timer.quarantined_name}

        def resolve_id() -> str | None:
            """Exact id, else a unique prefix; ambiguous refuses,
            unknown is not_found.  None means the active session."""
            if not session_id:
                return None
            if session_id in timer.sessions:
                return session_id
            matches = [sid for sid in timer.sessions
                       if sid.startswith(session_id)]
            if len(matches) == 1:
                return matches[0]
            if not matches:
                raise LookupError("no such focus session")
            raise ValueError(
                "that session id prefix matches more than one "
                "session — use the full id")

        if action == "status":
            status = svc.status()
            return base(status=status, state=status["state"],
                        active=status["active"],
                        elapsed_seconds=status["elapsed_seconds"],
                        today=status["today"],
                        sessions_total=len(timer.sessions),
                        **store_state)
        if action == "sessions":
            rows = [_session_row(s) for s in sorted(
                timer.sessions.values(),
                key=lambda s: (s.started_at, s.id), reverse=True)
                if needle in s.id.lower()
                or needle in s.label.lower()
                or needle in s.status.lower()]
            page, paging = _fq_page(rows, limit, offset)
            return base(sessions=page, **paging, **store_state)
        if action == "session":
            resolved = resolve_id()
            return base(
                session=_session_row(timer.sessions[resolved]),
                **store_state)
        if action == "today":
            summary = svc.today()
            rows = [row for row in summary["by_label"]
                    if needle in row["label"].lower()]
            page, paging = _fq_page(rows, limit, offset)
            return base(today=summary, by_label=page,
                        total_seconds=summary["total_seconds"],
                        sessions_today=summary["sessions"],
                        **paging, **store_state)
        if action in ("week", "month"):
            review = svc.week() if action == "week" else svc.month()
            return base(review=review.render_markdown(),
                        review_data=review.to_dict(),
                        **store_state)
        # Writes.  The organ validates state before mutating and
        # rolls back on a failed save.
        if action == "start":
            session = svc.start(label=label, mix_id=mix_id,
                                mix_title=mix_title)
        elif action == "pause":
            session = timer.pause(resolve_id())
        elif action == "resume":
            session = timer.resume(resolve_id())
        elif action == "stop":
            session = timer.stop(resolve_id(), note=note)
        elif action == "interrupt":
            session = timer.interrupt(resolve_id(), note=note)
        else:  # attach
            session = timer.attach_mix(
                resolve_id(), mix_id, mix_title)
        return base(
            session=_session_row(session),
            store_corrupt=bool(timer.store_corrupt),
            dropped_rows=int(timer.dropped_rows),
            quarantined=timer.quarantined_name)
    except LookupError:
        return _fq_err("no such focus session",
                       kind="not_found", action=action)
    except KeyError:
        return _fq_err("no such focus session",
                       kind="not_found", action=action)
    except ValueError as exc:
        # Organ refusals (already running, nothing running,
        # symlinked store, ambiguous prefix) are refused, with
        # the organ's path-free, content-free message.
        return _fq_err(str(exc)[:400] or "focus refused",
                       kind="refused", action=action)
    except OSError:
        return _fq_err("the focus store could not be written",
                       kind="unavailable", action=action)
    except Exception:  # noqa: BLE001 - honest report, no echo
        return _fq_err("focus failed", kind="upstream",
                       action=action)


def _corrupt_line(out: dict[str, Any]) -> str | None:
    if out.get("store_corrupt"):
        return ("store: damaged — named here and quarantined by "
                "name on the next save, never silently emptied.")
    if out.get("dropped_rows"):
        return (f"store: {out['dropped_rows']} damaged row(s) "
                "dropped and counted, never invented.")
    return None


def format_focus_query(out: dict[str, Any]) -> str:
    """Plain-words reply for chat/CLI/brain surfaces (legacy
    shapes kept)."""
    if not isinstance(out, dict):
        return "focus: no result"
    if not out.get("ok"):
        return str(out.get("error") or "focus failed")
    action = out.get("action", "")
    corrupt = _corrupt_line(out)
    if action == "status":
        active = out.get("active")
        today = out.get("today") or {}
        lines = []
        if active is None:
            lines.append("no focus session running.")
        else:
            state = ("paused" if out.get("state") == "paused"
                     else "running")
            label = f" ({active['label']})" if active.get(
                "label") else ""
            lines.append(
                f"focus {state}{label} — "
                f"{format_duration(out.get('elapsed_seconds', 0))} "
                "so far.")
        lines.append(
            f"today: {format_duration(today.get('total_seconds', 0))} "
            f"across {today.get('sessions', 0)} session(s)")
        if corrupt:
            lines.append(corrupt)
        return "\n".join(lines)
    if action == "home":
        return f"focus home: {out.get('home')}"
    if action == "actions":
        names = ", ".join(r["name"]
                          for r in out.get("catalogue", []))
        return (f"focus actions ({out.get('count', 0)} of "
                f"{out.get('total', 0)}): {names}")
    if action == "sessions":
        rows = out.get("sessions", [])
        if not rows:
            return "no focus sessions yet."
        lines = [f"focus sessions ({out.get('count', 0)} of "
                 f"{out.get('total', 0)}):"]
        for row in rows:
            label = row.get("label") or "untitled"
            lines.append(
                f"  {row['id']} · {row['status']} · {label} · "
                f"{format_duration(row.get('elapsed_seconds', 0))} · "
                f"{row.get('interruptions', 0)} interruption(s)")
        if corrupt:
            lines.append(corrupt)
        return "\n".join(lines)
    if action == "session":
        row = out.get("session") or {}
        label = row.get("label") or "untitled"
        return (f"{row.get('id')} · {row.get('status')} · {label} · "
                f"{format_duration(row.get('elapsed_seconds', 0))} · "
                f"{row.get('interruptions', 0)} interruption(s)")
    if action == "today":
        summary = out.get("today") or {}
        lines = [f"today: "
                 f"{format_duration(summary.get('total_seconds', 0))} "
                 f"across {summary.get('sessions', 0)} session(s)"]
        for row in out.get("by_label", []):
            lines.append(
                f"  {row['label']}: "
                f"{format_duration(row['seconds'])} "
                f"({row['sessions']}×, {row['interruptions']} "
                "interruptions)")
        if corrupt:
            lines.append(corrupt)
        return "\n".join(lines)
    if action in ("week", "month"):
        return str(out.get("review") or "")
    session = out.get("session") or {}
    label = session.get("label") or "untitled"
    if action == "start":
        return f"focus started ({label})."
    if action == "pause":
        return (f"paused ({label}).\n"
                f"{format_duration(session.get('elapsed_seconds', 0))} "
                "focused so far.")
    if action == "resume":
        return f"resumed ({label})."
    if action == "stop":
        lines = [f"stopped ({label}) — "
                 f"{format_duration(session.get('elapsed_seconds', 0))} "
                 "focused."]
        if session.get("interruptions"):
            lines.append(
                f"{session['interruptions']} interruption(s) logged.")
        return "\n".join(lines)
    if action == "interrupt":
        return (f"interruption logged ({label}): "
                f"{session.get('interruptions', 0)} this session — "
                "still running.")
    if action == "attach":
        mix = session.get("mix_title") or session.get("mix_id")
        return f"mix attached to ({label}): {mix}."
    return "focus: done"
