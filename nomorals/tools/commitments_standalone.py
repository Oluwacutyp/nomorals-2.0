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

from ..commitments.query import (
    COMMITMENTS_QUERY_ACTIONS,
    commitments_is_write,
    commitments_query,
    format_commitments_query,
)
from ..commitments.service import CommitmentService
from ..core.policy import Capability

__all__ = ["register", "commitments_tool", "ACTIONS",
           "COMMITMENTS_QUERY_ACTIONS", "commitments_is_write",
           "commitments_query", "format_commitments_query"]

ACTIONS = COMMITMENTS_QUERY_ACTIONS + ("help",)
_FIELDS = {"home", "root", "what", "text", "deadline", "due",
           "promisee", "id", "commitment_id", "evidence", "query",
           "q", "state", "sender", "limit", "offset", "hours",
           "arm", "scheduler"}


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
    for key in ("home", "root"):
        raw = params.get(key)
        if raw is not None:
            if not isinstance(raw, (str, os.PathLike)) \
                    or not str(raw).strip():
                raise ValueError("home must be a non-blank path")
            return Path(os.path.expanduser(str(raw).strip()))
    settings = getattr(context, "settings", None) if context else None
    if settings is not None:
        for attr in ("home_path", "home", "workspace_dir"):
            home = getattr(settings, attr, None)
            if isinstance(home, (str, os.PathLike)) \
                    and str(home).strip():
                return Path(os.path.expanduser(str(home).strip()))
    if context is not None:
        home = getattr(context, "home", None)
        if isinstance(home, (str, os.PathLike)) and str(home).strip():
            return Path(os.path.expanduser(str(home).strip()))
    # Wave 225: NM_HOME first, legacy NOMORALS_HOME honoured,
    # blank is no home — never the cwd.
    for name in ("NM_HOME", "NOMORALS_HOME"):
        env = (os.environ.get(name) or "").strip()
        if env:
            return Path(os.path.expanduser(env))
    return None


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

    Wave 225: delegates to the one composed
    ``commitments_query``; legacy shapes kept.  params: home/root,
    what, deadline/due (epoch or free text), promisee,
    id/commitment_id, text (extract/note), evidence, query,
    state, sender, limit, offset, hours (remind window, 0 =
    every open item), arm (remind: arm one-shot reminder jobs).
    Garbage types and fields that do not belong to the action
    refuse by name instead of being coerced or ignored.
    """
    if params is not None and not isinstance(params, dict):
        raise ValueError("params must be an object")
    p = dict(params or {})
    p.update(kw)
    if action is not None and not isinstance(action, str):
        raise ValueError("action must be a string")
    action = str(action or "status").strip().lower().replace("-", "_")
    if action == "help":
        action = "actions"
    if action not in COMMITMENTS_QUERY_ACTIONS:
        raise ValueError(f"unknown commitments action; "
                         f"use one of {', '.join(ACTIONS)}")
    unknown = sorted(set(p) - _FIELDS)
    if unknown:
        raise ValueError(
            f"unknown field(s): {', '.join(unknown)}")
    if p.get("arm") is not None and not isinstance(p.get("arm"), bool):
        raise ValueError("arm must be a boolean")
    if p.get("arm") and action != "remind":
        raise ValueError(f"arm does not belong to commitments {action}")
    svc = _service(p, context)
    fields: dict[str, Any] = {}
    if p.get("query") is not None or p.get("q") is not None:
        fields["query"] = p.get("query", p.get("q"))
    for name in ("promisee", "state", "evidence", "sender",
                 "hours", "limit", "offset"):
        if p.get(name) is not None:
            fields[name] = p[name]
    cid = p.get("commitment_id", p.get("id"))
    if cid is not None:
        fields["commitment_id"] = cid
    if action == "add":
        fields["what"] = p.get("what", p.get("text"))
    elif action in ("supersede", "correct"):
        if p.get("what") is not None:
            fields["what"] = p["what"]
    elif p.get("what") is not None:
        fields["what"] = p["what"]
    if action in ("extract", "note"):
        fields["text"] = p.get("text", p.get("what"))
    elif p.get("text") is not None and action != "add":
        fields["text"] = p["text"]
    deadline = p.get("deadline", p.get("due"))
    if deadline is not None:
        fields["deadline"] = deadline
    if action == "audit" and "limit" not in fields:
        fields["limit"] = 20
    if action in ("list", "search", "reliability") \
            and "limit" not in fields:
        fields["limit"] = 1_000_000
    out = commitments_query(action, service=svc, **fields)
    if not out.get("ok"):
        raise ValueError(str(out.get("error")
                             or "commitments failed"))
    if action == "status":
        return {"ok": True, **out["status"], "reply": out["reply"],
                "source": out["source"]}
    if action == "remind":
        result: dict[str, Any] = {
            "ok": True, "reminders": out["reminders"],
            "count": out["total"], "reply": out["reply"],
            "source": out["source"]}
        if p.get("arm"):
            scheduler = _scheduler_for(p, context, registry)
            if scheduler is None:
                return {"ok": False,
                        "error": "cannot arm reminders: no scheduler "
                                 "reachable from this call — arm from "
                                 "the brain tool (registry) or pass a "
                                 "scheduler"}
            armed, already = _arm_reminders(
                svc, out["reminders"], scheduler)
            result["armed"] = armed
            result["already_armed"] = already
            result["unarmed_no_deadline"] = [
                r["id"] for r in out["reminders"]
                if r.get("deadline") is None]
        return result
    return out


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
    def commitments(action: Any = 'status', what: Any = None, deadline: Any = None,
            promisee: Any = None, id: Any = None, evidence: Any = None,
            text: Any = None, limit: Any = None, hours: Any = None, arm: Any = None,
            home: Any = None) -> dict[str, Any]:
        _params = {k: v for k, v in {"what": what, "deadline": deadline, "promisee": promisee, "id": id, "evidence": evidence, "text": text, "limit": limit, "hours": hours, "arm": arm, "home": home}.items()
                   if v is not None}
        return commitments_tool(action, _params, context, registry=registry)
