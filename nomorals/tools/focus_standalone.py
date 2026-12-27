"""Focus brain tool — deep-work sessions for Devon herself.

Census #20: ``nomorals/focus`` had chat + CLI twins and the
``focus_mix`` tool could assemble/play mixes, but no brain tool
could start, pause, resume, stop or read a focus session, and
``FocusTimer.interrupt()`` had no verb anywhere. This registers the
``focus`` tool delegating :class:`~nomorals.focus.service.FocusService`
(the same service chat ``/focus`` and ``nm focus`` run), over the
same timer. Mixes stay on the ``focus_mix`` tool — this surface
links sessions to mixes (``start`` takes ``mix_id``/``mix_title``),
it does not re-implement them.

Wave 222 parity composition: ``focus_query`` /
``format_focus_query`` (in :mod:`nomorals.focus.query`, so the
endpoint, CLI and chat handler compose the same organ without a
second store) — this tool delegates to that one query, legacy
shapes kept, garbage types and irrelevant fields refused by name
instead of coerced or silently ignored.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..focus.query import (
    FOCUS_QUERY_ACTIONS,
    focus_is_write,
    focus_query,
    format_focus_query,
)
from ..focus.service import FocusService, handle_focus_command

__all__ = ["register", "focus_tool", "ACTIONS",
           "FOCUS_QUERY_ACTIONS", "focus_is_write", "focus_query",
           "format_focus_query"]

ACTIONS = ("status", "start", "pause", "resume", "stop", "interrupt",
           "today", "week", "month", "help", "sessions", "session",
           "attach", "actions", "home")

_PARAMS = ("home", "root", "label", "note", "mix_id", "mix_title",
           "session_id", "query", "limit", "offset")


def _home_of(context: Any, params: dict) -> Path | None:
    for name in ("home", "root"):
        value = params.get(name)
        if value is None or (isinstance(value, str)
                             and not value.strip()):
            continue
        if not isinstance(value, (str, os.PathLike)):
            raise ValueError(f"focus {name} must be a path")
        return Path(os.path.expanduser(os.fspath(value).strip()))
    settings = getattr(context, "settings", None) if context else None
    home = None
    if settings is not None:
        home = getattr(settings, "home_path", None) or \
            getattr(settings, "home", None)
    if isinstance(home, (str, os.PathLike)) and str(home).strip():
        return Path(os.path.expanduser(os.fspath(home).strip()))
    # Slice 196: was ``NOMORALS_HOME`` only — NM_HOME was never
    # consulted, so the tool raised "needs a home" with NM_HOME set.
    # Legacy name still wins when set (matching health/form.py);
    # NM_HOME is the fallback.  Wave 222: a blank value is no home
    # at all, never a cwd-relative path.
    for name in ("NOMORALS_HOME", "NM_HOME"):
        env = (os.environ.get(name) or "").strip()
        if env:
            return Path(os.path.expanduser(env))
    return None


def focus_tool(action: str = "status",
               params: dict | None = None,
               context: Any = None,
               **kw: Any) -> dict[str, Any]:
    """Direct-callable handler (the registered tool wraps this).

    params: home/root (state location), label, note, mix_id,
    mix_title, session_id, query, limit, offset.  Unknown params
    and garbage types refuse by name; legacy error shapes kept
    (``{"ok": False, "error": …}``, ValueError for an unknown
    action or a missing home).
    """
    if params is not None and not isinstance(params, dict):
        raise ValueError("focus params must be an object")
    p = dict(params or {})
    p.update(kw)
    unknown = sorted(set(p) - set(_PARAMS))
    if unknown:
        return {"ok": False, "error_kind": "bad_input",
                "error": "unknown focus field(s): "
                         + ", ".join(unknown),
                "reply": "unknown focus field(s): "
                         + ", ".join(unknown)}
    if action is not None and not isinstance(action, str):
        raise ValueError("focus action must be a string")
    action = (action or "status").strip().lower().replace("-", "_")
    if action not in ACTIONS:
        raise ValueError(f"unknown focus action {action!r}; "
                         f"use one of {', '.join(ACTIONS)}")
    home = _home_of(context, p)
    if home is None:
        raise ValueError(
            "focus tool needs a home: pass params.home or run with a "
            "registry context carrying settings.home_path")
    if action == "help":
        svc = FocusService(home=home)
        return {"ok": True,
                "reply": handle_focus_command("help", svc)}
    fields = {name: p[name] for name in _PARAMS
              if name in p and name not in ("home", "root")}
    fields.setdefault("limit", 100000)
    out = focus_query(action, home=str(home), **fields)
    if not out.get("ok"):
        return {"ok": False, "error": out.get("error"),
                "error_kind": out.get("error_kind"),
                "reply": out.get("reply")}
    if action == "status":
        return {"ok": True, **out["status"], "reply": out["reply"],
                "source": out["source"]}
    if action == "today":
        return {"ok": True, "today": out["today"],
                "by_label": out["by_label"], "count": out["count"],
                "total": out["total"], "has_more": out["has_more"],
                "reply": out["reply"], "source": out["source"]}
    if action in ("week", "month"):
        return {"ok": True, "review": out["review"],
                "reply": out["reply"], "source": out["source"]}
    return {k: v for k, v in out.items() if k != "status"}


def register(registry: Any) -> None:
    """Attach the focus tool to a registry (tools/show.py pattern)."""
    context = registry.context

    @registry.register(
        "focus",
        description=(
            "Deep-work focus sessions: the session ledger (pauses "
            "subtracted, interruptions counted, nothing estimated). "
            "Actions: status (live session + today's totals); "
            "sessions/session (paged ledger reads); start "
            "(params.label, mix_id/mix_title to attach a focus mix); "
            "pause; resume; stop (params.note); interrupt "
            "(params.note — logs an interruption without stopping the "
            "session); attach (params.mix_id); today (per-label "
            "totals); week/month (the weekly/monthly review over "
            "commitments + decisions + focus); actions/home. Mixes "
            "themselves live on the focus_mix tool. No caps by "
            "default (NM_FOCUS_MAX_LIST, 0=unlimited)."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "action": "str — " + " | ".join(ACTIONS),
            "label": "str — session label (start)",
            "note": "str — stop/interrupt note",
            "mix_id": "str — focus mix id to attach (start/attach)",
            "mix_title": "str — focus mix title to attach",
            "session_id": "str — session id or unique prefix",
            "query": "str — filter (actions/sessions/today)",
            "limit": "int — page size >= 1",
            "offset": "int — page offset >= 0",
            "home": "str — home dir (state location override)",
        },
    )
    def focus(action: Any = 'status', label: Any = None, note: Any = None,
            mix_id: Any = None, mix_title: Any = None, session_id: Any = None,
            query: Any = None, limit: Any = None, offset: Any = None,
            home: Any = None) -> dict[str, Any]:
        _params = {k: v for k, v in {"label": label, "note": note, "mix_id": mix_id, "mix_title": mix_title, "session_id": session_id, "query": query, "limit": limit, "offset": offset, "home": home}.items()
                   if v is not None}
        return focus_tool(action, _params, context)
