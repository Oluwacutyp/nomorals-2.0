"""Spaced-repetition due reminders for /learn.

The census gap: flashcards had no due-reminder job — due cards sat
silent in the mistake notebook until the owner happened to ask.
This module registers one durable daily job (08:00 local) running
the ``__learn_due_tick__`` tool (``tools/autonomy.py``): when cards
are due it publishes a short nudge to the owner via the Notifier
(``/learn flashcards due`` to see them); when nothing is due it
publishes nothing. Idempotent by name; a stale spec is replaced.
"""

from __future__ import annotations

import contextlib
from typing import Any

from ..core.logging_setup import get_logger

__all__ = ["LEARN_DUE_JOB", "LEARN_DUE_SPEC", "ensure_learn_due_job",
           "run_learn_due_tick_once"]

_log = get_logger(__name__)

LEARN_DUE_JOB = "learn due reminder"
LEARN_DUE_SPEC = "cron 0 8 * * *"
LEARN_DUE_TOOL = "__learn_due_tick__"


def ensure_learn_due_job(scheduler: Any, *,
                         spec: str = LEARN_DUE_SPEC) -> Any | None:
    """Register the daily learn-due job; idempotent by name.

    A job with the same name but a stale spec is replaced; a job that
    already matches is returned untouched. Best-effort — a scheduler
    that cannot store the job returns None rather than raising.
    """
    if scheduler is None:
        return None
    try:
        for job in scheduler.list_jobs() or []:
            if isinstance(job, dict):
                name, job_spec, job_id = (job.get("name"), job.get("spec"),
                                          job.get("id"))
            else:
                name = getattr(job, "name", None)
                job_spec = getattr(job, "spec", None)
                job_id = getattr(job, "id", None)
            if name != LEARN_DUE_JOB:
                continue
            if job_spec == spec:
                return job
            with contextlib.suppress(Exception):
                scheduler.remove(job_id)
            break
        return scheduler.add(
            LEARN_DUE_JOB, spec, "tool",
            {"tool": LEARN_DUE_TOOL, "args": {}}, routine=True)
    except Exception:
        _log.debug("learn due job not registered", exc_info=True)
        return None


def run_learn_due_tick_once(*, context: Any = None,
                            notifier: Any = None,
                            notebook: Any = None) -> dict[str, Any]:
    """One due-reminder tick. Never raises.

    Loads the mistake notebook, counts due cards, and — only when
    cards are due — publishes a nudge to the owner via the Notifier
    (when one is given). Returns the payload either way so the job
    history shows what happened.
    """
    summary: dict[str, Any] = {"ok": True, "due": 0, "total": 0,
                               "notified": False, "error": ""}
    try:
        if notebook is None:
            from .flashcards import MistakeNotebook

            notebook = MistakeNotebook.load()
        stats = notebook.stats()
        due = int(stats.get("due", 0))
        summary["due"] = due
        summary["total"] = int(stats.get("total", 0))
        if not due:
            return summary
        body = (f"📝 {due} flashcard(s) due for review "
                f"({summary['total']} in your mistake notebook) — "
                "/learn flashcards due to see them, "
                "/learn flashcards review <id> <grade 1-4> to grade one.")
        if notifier is not None:
            notifier.publish("learn_due", "flashcards due", body)
            summary["notified"] = True
        summary["body"] = body
        return summary
    except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
        return {"ok": False, "due": 0, "total": 0, "notified": False,
                "error": f"learn due tick failed: {exc}"}
