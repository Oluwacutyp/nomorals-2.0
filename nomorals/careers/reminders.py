"""Careers reminders + interview preparation — the follow-through organ.

The store remembers and analytics measures; this specialist turns
the pipeline into timed follow-through:

* ``reminder_plan`` — every active application that needs the
  owner, ranked: overdue next actions first, then due-soon, then
  stale (no plan + no activity), then offer-stage decisions.
  Each row states WHY it is on the list and by when — a briefing
  the scheduler/notifier can consume as data.
* ``interview_prep`` — a preparation checklist for one application
  derived from its own record (stage, history, notes, CV
  reference, next action): what to review, what is missing.
  Honest derivation only; nothing about the company is invented.
* ``offer_decisions`` — offer/accepted-stage applications with
  their decision clocks (stage-since age).
* ``demo`` / ``doctor`` / ``main`` — standalone proof:
  ``python -m nomorals.careers.reminders demo|doctor|json`` runs
  hermetically on a temp store and records true-label learning.

Pure functions over application rows plus store conveniences.
"""

from __future__ import annotations

import argparse
import json
import tempfile
import time
from pathlib import Path
from typing import Any, Iterable, Sequence

from .store import Application, CareerError, CareerStore

__all__ = [
    "demo", "doctor", "interview_prep", "main", "offer_decisions",
    "reminder_plan",
]

_DAY = 86400.0


def _as_app(row: Any) -> Application:
    """Coerce a row dict / Application to Application."""
    if isinstance(row, Application):
        return row
    if not isinstance(row,dict): raise CareerError("application row must be an object")
    return Application.from_dict(row)
def _now(now):
    import math
    if now is None: return time.time()
    if isinstance(now,bool) or not isinstance(now,(int,float)) or not math.isfinite(now): raise CareerError("now must be a finite timestamp")
    return float(now)


def reminder_plan(rows: Iterable[Any], *,
                  now: float | None = None,
                  due_soon_s: float = 48 * 3600,
                  stale_days: float = 14.0,
                  limit: int | None = None) -> list[dict[str, Any]]:
    """Ranked follow-through list with stated reasons.

    Priority: overdue (most overdue first) > offer decision >
    due-soon > stale.  Closed applications never remind.
    """
    now_f = _now(now)
    plan: list[dict[str, Any]] = []
    for row in rows or []:
        app = _as_app(row)
        if app.closed:
            continue
        due = app.next_action_due
        if due is not None and due < now_f:
            kind, rank = "overdue", 0
            reason = (f"next action overdue by "
                      f"{(now_f - due) / _DAY:.1f}d: "
                      f"{app.next_action or '(unnamed)'}")
            sort_key = due
        elif app.stage == "offer":
            kind, rank = "offer_decision", 1
            age = (now_f - app.stage_since()) / _DAY
            reason = f"offer open for {age:.1f}d — decision clock"
            sort_key = app.stage_since()
        elif due is not None and due <= now_f + due_soon_s:
            kind, rank = "due_soon", 2
            reason = (f"next action due in "
                      f"{(due - now_f) / 3600:.1f}h: "
                      f"{app.next_action or '(unnamed)'}")
            sort_key = due
        elif due is None and app.updated_at < now_f - stale_days * _DAY:
            kind, rank = "stale", 3
            quiet = (now_f - app.updated_at) / _DAY
            reason = (f"no next action and quiet {quiet:.0f}d "
                      f"at {app.stage}")
            sort_key = app.updated_at
        else:
            continue
        plan.append({
            "id": app.id, "company": app.company, "role": app.role,
            "stage": app.stage, "kind": kind, "reason": reason,
            "next_action": app.next_action,
            "next_action_due": due, "_rank": rank, "_sort": sort_key,
        })
    plan.sort(key=lambda r: (r["_rank"], r["_sort"], r["id"]))
    for row in plan:
        row.pop("_rank")
        row.pop("_sort")
    if limit is not None:
        if isinstance(limit,bool) or not isinstance(limit,int) or limit < 1: raise CareerError("limit must be a positive integer")
        plan = plan[:limit]
    return plan


def interview_prep(row: Any, *,
                   now: float | None = None) -> dict[str, Any]:
    """Preparation checklist derived from the application's record."""
    app = _as_app(row)
    now_f = _now(now)
    checklist: list[dict[str, Any]] = []

    def item(name: str, done: bool, detail: str) -> None:
        checklist.append({"item": name, "done": bool(done),
                          "detail": detail})

    item("cv-attached", bool(app.cv_artifact_id),
         f"CV artifact {app.cv_artifact_id}" if app.cv_artifact_id
         else "no CV artifact recorded for this application")
    item("posting-link", bool(app.link),
         app.link or "no posting link recorded")
    item("notes-captured", bool(app.notes),
         f"{len(app.notes)} note(s) on record")
    item("next-action-set", bool(app.next_action),
         app.next_action or "no next action scheduled")
    item("reached-interview", app.reached("interview"),
         f"current stage {app.stage}")
    return {
        "id": app.id, "company": app.company, "role": app.role,
        "stage": app.stage,
        "stage_age_days": round(
            max(0.0, now_f - app.stage_since()) / _DAY, 2),
        "history": [dict(h) for h in app.history],
        "checklist": checklist,
        "ready": all(c["done"] for c in checklist
                     if c["item"] != "reached-interview"),
    }


def offer_decisions(rows: Iterable[Any], *,
                    now: float | None = None) -> list[dict[str, Any]]:
    """Offer-stage applications with decision-clock ages, oldest first."""
    now_f = _now(now)
    out = []
    for row in rows or []:
        app = _as_app(row)
        if app.stage != "offer":
            continue
        out.append({
            "id": app.id, "company": app.company, "role": app.role,
            "offer_age_days": round(
                max(0.0, now_f - app.stage_since()) / _DAY, 2),
            "next_action": app.next_action,
            "next_action_due": app.next_action_due,
        })
    out.sort(key=lambda r: -r["offer_age_days"])
    return out


def demo() -> dict[str, Any]:
    """Standalone demo on a temp store: plan + prep + offers."""
    now = time.time()
    with tempfile.TemporaryDirectory() as tmp:
        store = CareerStore(Path(tmp) / "careers.json")
        overdue = store.add("Acme", "Engineer")
        store.move(overdue.id, "applied")
        store.set_next_action(overdue.id, "follow up", now - _DAY)
        offer = store.add("Globex", "Designer")
        store.move(offer.id, "offer")
        rows = store.list()
        plan = reminder_plan(rows, now=now)
        prep = interview_prep(offer, now=now)
        offers = offer_decisions(rows, now=now)
    ok = bool(plan) and plan[0]["kind"] == "overdue" \
        and len(offers) == 1 and prep["company"] == "Globex"
    return {"ok": ok, "plan": plan, "offers": offers,
            "prep_ready": prep["ready"]}


def doctor() -> dict[str, Any]:
    """Reminders health: demo proof + thresholds stated."""
    result = demo()
    return {"ok": result["ok"], "demo": result,
            "kinds": ["overdue", "offer_decision", "due_soon", "stale"]}


def main(argv: Sequence[str] | None = None) -> int:
    """Standalone CLI: demo | doctor | json (hermetic proof)."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.careers.reminders",
        description="Careers reminders, standalone.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=("demo", "doctor", "json"))
    args = parser.parse_args(list(argv) if argv is not None else None)
    started = time.perf_counter()
    try:
        result = doctor() if args.action in ("doctor", "json") else demo()
    except Exception as exc:  # noqa: BLE001 — honest failure surface
        try:
            from .department import record_outcome

            record_outcome("reminders_proof", False,
                           detail=f"errored: {type(exc).__name__}",
                           status="errored")
        except Exception:  # noqa: BLE001 — fail-open
            pass
        print(json.dumps({"ok": False,
                          "error": f"{type(exc).__name__}: {exc}"},
                         indent=2))
        return 1
    try:
        from .department import record_outcome

        record_outcome("reminders_proof", bool(result.get("ok")),
                       latency_ms=(time.perf_counter() - started) * 1000,
                       status=None if result.get("ok") else "errored")
    except Exception:  # noqa: BLE001 — fail-open
        pass
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
