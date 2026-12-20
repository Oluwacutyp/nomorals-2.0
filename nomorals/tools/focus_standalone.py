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
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..focus.service import FocusService, handle_focus_command

__all__ = ["register", "focus_tool", "ACTIONS"]

ACTIONS = ("status", "start", "pause", "resume", "stop", "interrupt",
           "today", "week", "month", "help")


def _home_of(context: Any, params: dict) -> Path | None:
    if params.get("home"):
        return Path(str(params["home"]))
    if params.get("root"):
        return Path(str(params["root"]))
    settings = getattr(context, "settings", None) if context else None
    home = None
    if settings is not None:
        home = getattr(settings, "home_path", None) or \
            getattr(settings, "home", None)
    if home:
        return Path(str(home))
    # Slice 196: was ``NOMORALS_HOME`` only — NM_HOME was never
    # consulted, so the tool raised "needs a home" with NM_HOME set.
    # Legacy name still wins when set (matching health/form.py); NM_HOME
    # is the fallback. Neither set still returns None (the tool raises).
    env = os.environ.get("NOMORALS_HOME") or os.environ.get("NM_HOME")
    return Path(env) if env else None


def _service(params: dict, context: Any = None) -> FocusService:
    home = _home_of(context, params)
    if home is None:
        raise ValueError(
            "focus tool needs a home: pass params.home or run with a "
            "registry context carrying settings.home_path")
    return FocusService(home=home)


def focus_tool(action: str = "status",
               params: dict | None = None,
               context: Any = None,
               **kw: Any) -> dict[str, Any]:
    """Direct-callable handler (the registered tool wraps this).

    params: home/root (state location), label, note, mix_id, mix_title.
    """
    p = dict(params or {})
    p.update({k: v for k, v in kw.items() if v not in (None, "")})
    action = (action or "status").strip().lower()
    if action not in ACTIONS:
        raise ValueError(f"unknown focus action {action!r}; "
                         f"use one of {', '.join(ACTIONS)}")
    svc = _service(p, context)
    if action == "status":
        return {"ok": True, **svc.status()}
    if action == "today":
        return {"ok": True, "today": svc.today(),
                "reply": handle_focus_command("today", svc)}
    if action in ("week", "month"):
        review = svc.week() if action == "week" else svc.month()
        return {"ok": True, "review": review.render_markdown(),
                "reply": review.render_markdown()}
    if action == "start":
        try:
            s = svc.start(label=str(p.get("label") or ""),
                          mix_id=str(p.get("mix_id") or ""),
                          mix_title=str(p.get("mix_title") or ""))
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "session": s.to_dict(),
                "reply": f"focus started ({s.label or 'untitled'})."}
    if action in ("pause", "resume"):
        try:
            s = svc.pause() if action == "pause" else svc.resume()
        except (KeyError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "session": s.to_dict(),
                "reply": f"{action}d ({s.label or 'untitled'})."}
    if action == "stop":
        try:
            s = svc.stop(note=str(p.get("note") or ""))
        except (KeyError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "session": s.to_dict(),
                "reply": f"stopped ({s.label or 'untitled'})."}
    if action == "interrupt":
        try:
            s = svc.interrupt(note=str(p.get("note") or ""))
        except (KeyError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "session": s.to_dict(),
                "reply": f"interruption logged ({s.label or 'untitled'}): "
                         f"{s.interruptions} this session."}
    return {"ok": True, "reply": handle_focus_command("help", svc)}


def register(registry: Any) -> None:
    """Attach the focus tool to a registry (tools/show.py pattern)."""
    context = registry.context

    @registry.register(
        "focus",
        description=(
            "Deep-work focus sessions: the session ledger (pauses "
            "subtracted, interruptions counted, nothing estimated). "
            "Actions: status (live session + today's totals); start "
            "(params.label, mix_id/mix_title to attach a focus mix); "
            "pause; resume; stop (params.note); interrupt "
            "(params.note — logs an interruption without stopping the "
            "session); today (per-label totals); week/month (the "
            "weekly/monthly review over commitments + decisions + "
            "focus). Mixes themselves live on the focus_mix tool. No "
            "caps by default (NM_FOCUS_MAX_LIST, 0=unlimited)."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "action": "str — " + " | ".join(ACTIONS),
            "label": "str — session label (start)",
            "note": "str — stop/interrupt note",
            "mix_id": "str — focus mix id to attach (start)",
            "mix_title": "str — focus mix title to attach (start)",
            "home": "str — home dir (state location override)",
        },
    )
    def focus(action: str = "status",
              params: dict | None = None,
              **kw: Any) -> dict[str, Any]:
        return focus_tool(action, params, context, **kw)
