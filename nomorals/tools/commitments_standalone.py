"""Commitments brain tool — the obligation layer for Devon herself.

Census #20: ``nomorals/commitments`` had chat + weekly-review, but
no brain tool — Devon could surface promises, never add, keep or
break one from her own tool loop. This registers the ``commitments``
tool delegating :class:`~nomorals.commitments.service.CommitmentService`
(the same service chat ``/commitments`` and ``nm commitments`` run),
over the same ledger. Household shared commitments compose read-only
here (see the service: they appear once ``feat/health-life-people``
merges; household transitions stay on ``/household`` / the
``household`` tool).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ..commitments.service import (
    CommitmentService,
    handle_commitments_command,
)
from ..core.policy import Capability

__all__ = ["register", "commitments_tool", "ACTIONS"]

ACTIONS = ("status", "list", "add", "kept", "broken", "cancel",
           "overdue", "due", "reliability", "verify", "household",
           "extract", "audit", "remind", "help")


def _scheduler_for(params: dict, context: Any,
                   registry: Any) -> Any | None:
    """The canonical scheduler, for arming reminder jobs.

    Same resolution as the ``scheduling`` tool (registry cache →
    context facade → context extras); None when no scheduler is
    reachable — arming then fails honestly instead of pretending.
    """
    sched = params.get("scheduler")
    if sched is not None:
        return sched
    if registry is not None:
        try:
            from .scheduling import _scheduler as _sched_from_registry

            return _sched_from_registry(registry)
        except Exception:  # noqa: BLE001 — fall through to context
            pass
    facade = getattr(context, "scheduler_facade", None) if context else None
    if facade is not None and getattr(facade, "agent_scheduler", None):
        return facade.agent_scheduler
    extras = getattr(context, "extras", None) if context else None
    if isinstance(extras, dict) and extras.get("scheduler") is not None:
        return extras["scheduler"]
    return None


def _arm_reminders(svc: CommitmentService, rows: list[dict],
                   scheduler: Any) -> tuple[list[dict], list[dict]]:
    """Arm one-shot message jobs for due items with a deadline.

    Overdue → ``in 15 minutes``; future deadline → ``at <deadline>``.
    No-deadline items cannot be armed to a time and are reported, not
    guessed. Jobs are named ``reminder: commitment <id>`` and deduped
    by that name, so arming twice never double-nags. Returns
    (armed, already_armed).
    """
    from datetime import datetime

    armed: list[dict] = []
    already: list[dict] = []
    try:
        existing = scheduler.list_page(
            page=1, per_page=0, filter_text="commitment",
            state="all").get("jobs", [])
    except Exception:  # noqa: BLE001 — dedupe is best-effort
        existing = []
    have = {str(j.get("name", "")) for j in existing}
    for row in rows:
        name = f"reminder: commitment {row['id']}"
        if name in have:
            already.append({"id": row["id"], "job": name})
            continue
        deadline = row.get("deadline")
        if deadline is None:
            continue
        if row.get("overdue"):
            spec = "in 15 minutes"
            when = "in 15 minutes"
        else:
            when = datetime.fromtimestamp(float(deadline)).strftime(
                "%Y-%m-%d %H:%M")
            spec = f"at {when}"
        job = scheduler.add(name, spec, "message",
                            {"text": f"⏰ reminder: {row['nudge']}"})
        armed.append({"id": row["id"], "job": name, "when": when,
                      "job_id": job.get("id") if isinstance(job, dict)
                      else None})
    return armed, already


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


def _service(params: dict, context: Any = None) -> CommitmentService:
    home = _home_of(context, params)
    if home is None:
        raise ValueError(
            "commitments tool needs a home: pass params.home or run "
            "with a registry context carrying settings.home_path")
    return CommitmentService(home=home)


def commitments_tool(action: str = "status",
                     params: dict | None = None,
                     context: Any = None,
                     registry: Any = None,
                     **kw: Any) -> dict[str, Any]:
    """Direct-callable handler (the registered tool wraps this).

    params: home/root (state location), what, deadline (ISO date,
    epoch, or free text like "by Friday"), promisee, id, text
    (extract), limit, hours (remind window, 0 = every open item),
    arm (remind: arm one-shot reminder jobs — needs a scheduler,
    from the registry or the context).
    """
    p = dict(params or {})
    p.update({k: v for k, v in kw.items() if v not in (None, "")})
    action = (action or "status").strip().lower()
    if action not in ACTIONS:
        raise ValueError(f"unknown commitments action {action!r}; "
                         f"use one of {', '.join(ACTIONS)}")
    svc = _service(p, context)
    ledger = svc.ledger
    if action == "status":
        return {"ok": True, **svc.status()}
    if action == "remind":
        try:
            hours = float(p.get("hours", 24))
        except (TypeError, ValueError):
            hours = 24.0
        window = 0.0 if hours == 0 else max(0.0, hours) * 3600.0
        rows = svc.reminders(window)
        out: dict[str, Any] = {"ok": True, "reminders": rows,
                               "count": len(rows),
                               "reply": handle_commitments_command(
                                   f"remind {hours:g}", svc)}
        if p.get("arm"):
            scheduler = _scheduler_for(p, context, registry)
            if scheduler is None:
                return {"ok": False,
                        "error": "cannot arm reminders: no scheduler "
                                 "reachable from this call — arm from "
                                 "the brain tool (registry) or pass a "
                                 "scheduler"}
            armed, already = _arm_reminders(svc, rows, scheduler)
            out["armed"] = armed
            out["already_armed"] = already
            out["unarmed_no_deadline"] = [
                r["id"] for r in rows if r.get("deadline") is None]
        return out
    if action in ("list", "overdue", "due", "reliability", "verify",
                  "household", "audit"):
        tail = action
        if action == "list" and p.get("promisee"):
            tail = f"list {p['promisee']}"
        if action == "reliability" and p.get("promisee"):
            tail = f"reliability {p['promisee']}"
        if action == "audit" and p.get("limit"):
            tail = f"audit {p['limit']}"
        return {"ok": True,
                "reply": handle_commitments_command(tail, svc)}
    if action == "add":
        what = str(p.get("what") or p.get("text") or "").strip()
        if not what:
            raise ValueError("add needs params.what (the promise)")
        deadline = None
        raw_due = p.get("deadline") or p.get("due")
        if raw_due is not None:
            from ..commitments.ledger import parse_deadline

            try:
                deadline = float(raw_due)
            except (TypeError, ValueError):
                deadline = parse_deadline(str(raw_due))
        c = svc.add(what=what, deadline=deadline,
                    promisee=p.get("promisee"),
                    source_text="brain tool: commitments add")
        return {"ok": True, "commitment": c.to_dict(),
                "reply": f"recorded: {c.id}: {c.what}"}
    if action in ("kept", "broken", "cancel"):
        ref = str(p.get("id") or p.get("commitment_id") or "")
        if not ref:
            raise ValueError(f"{action} needs params.id")
        c = svc.mark(action, ref, str(p.get("evidence") or ""))
        return {"ok": True, "commitment": c.to_dict(),
                "reply": f"marked {action}: {c.what} [{c.id}]",
                "reliability": ledger.reliability_sentence()}
    if action == "extract":
        text = str(p.get("text") or p.get("what") or "").strip()
        if not text:
            raise ValueError("extract needs params.text")
        added = svc.extract(text, promisee=p.get("promisee"))
        return {"ok": True,
                "added": [c.to_dict() for c in added],
                "reply": (f"recorded {len(added)} promise(s)"
                          if added else "no explicit promise found")}
    return {"ok": True,
            "reply": handle_commitments_command("help", svc)}


def register(registry: Any) -> None:
    """Attach the commitments tool to a registry (tools/show.py pattern)."""
    context = registry.context

    @registry.register(
        "commitments",
        description=(
            "The owner's obligation layer: every explicit promise, "
            "tracked until kept or broken, with reliability earned "
            "from the ledger alone. Actions: status (counts + "
            "reliability + household availability); list (open, "
            "personal + household-shared once merged); add "
            "(params.what, deadline ISO/epoch/free-text, promisee); "
            "kept|broken|cancel (params.id, evidence); overdue; due "
            "(next 24h); remind (params.hours, default 24, 0 = every "
            "open item — due-soon + overdue with nudge text; "
            "arm=true arms one-shot reminder jobs for items with a "
            "deadline, deduped by name, overdue in 15 minutes); "
            "reliability (params.promisee); verify "
            "(append-only replay proof); household (shared "
            "commitments, read-only here); extract (params.text — "
            "records only explicit promises, hedges record nothing); "
            "audit (params.limit). No caps by default "
            "(NM_COMMITMENTS_MAX_LIST, 0=unlimited)."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "action": "str — " + " | ".join(ACTIONS),
            "what": "str — the promise (add) or text (extract)",
            "deadline": "str|number — ISO date, epoch, or free text",
            "promisee": "str — who the promise is owed to",
            "id": "str — commitment id or unique prefix",
            "evidence": "str — evidence for kept/broken/cancel",
            "text": "str — text to extract promises from",
            "limit": "int — audit rows (0 = all)",
            "hours": "number — remind window in hours (0 = all open)",
            "arm": "bool — remind: arm one-shot reminder jobs",
            "home": "str — home dir (state location override)",
        },
    )
    def commitments(action: str = "status",
                    params: dict | None = None,
                    **kw: Any) -> dict[str, Any]:
        return commitments_tool(action, params, context,
                                registry=registry, **kw)
