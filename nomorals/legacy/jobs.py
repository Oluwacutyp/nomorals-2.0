"""Dead-man's watch job for the digital will.

The census gap: the will had no dead-man's-switch/executor-release
mechanism. The watch half is buildable — this module registers one
durable daily job (09:00 local) running the
``__legacy_watch_tick__`` tool (``tools/autonomy.py``): when the
owner has been silent past the watch window it publishes ONE nudge
to the owner via the Notifier (one per overdue episode — a fresh
check-in resets it), and publishes nothing otherwise.

The release half is genuinely impossible without key escrow: the
sealed body can only be revealed with the owner's vault key, and no
escrow exists — so the watch never contacts the executor and never
releases the sealed body. The nudge says exactly that. Unblocker:
an owner decision on an executor key-escrow design (see
``legacy/library.json``).
"""

from __future__ import annotations

import contextlib
from datetime import date
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger

__all__ = ["LEGACY_WATCH_JOB", "LEGACY_WATCH_SPEC",
           "ensure_legacy_watch_job", "run_legacy_watch_tick_once"]

_log = get_logger(__name__)

LEGACY_WATCH_JOB = "legacy watch"
LEGACY_WATCH_SPEC = "cron 0 9 * * *"
LEGACY_WATCH_TOOL = "__legacy_watch_tick__"


def _home_path(context: Any) -> Path | None:
    settings = getattr(context, "settings", None)
    if settings is None:
        return None
    home = getattr(settings, "home_path", None) or getattr(settings, "home", None)
    return Path(home) if home else None


def ensure_legacy_watch_job(scheduler: Any, *,
                            spec: str = LEGACY_WATCH_SPEC) -> Any | None:
    """Register the daily legacy-watch job; idempotent by name.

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
            if name != LEGACY_WATCH_JOB:
                continue
            if job_spec == spec:
                return job
            with contextlib.suppress(Exception):
                scheduler.remove(job_id)
            break
        return scheduler.add(
            LEGACY_WATCH_JOB, spec, "tool",
            {"tool": LEGACY_WATCH_TOOL, "args": {}}, routine=True)
    except Exception:
        _log.debug("legacy watch job not registered", exc_info=True)
        return None


def run_legacy_watch_tick_once(*, context: Any = None,
                               notifier: Any = None,
                               store: Any = None,
                               today: date | None = None) -> dict[str, Any]:
    """One watch tick. Never raises.

    Loads the will store (``<home>/data/legacy.json``), and — only
    when a will exists, the watch is armed, and the owner has been
    silent past the window without a nudge for this silence —
    publishes a nudge to the owner via the Notifier (when one is
    given) and records the nudge. Returns the payload either way so
    the job history shows what happened.
    """
    from .control import DEFAULT_WATCH_DAYS

    summary: dict[str, Any] = {"ok": True, "silent_days": 0,
                               "notified": False, "error": ""}
    try:
        if store is None:
            from .will import WillStore

            home = _home_path(context)
            if home is None:
                return {**summary, "ok": False,
                        "error": "no home path on context"}
            store = WillStore(str(home / "data" / "legacy.json"))
        will = store.get()
        if will is None:
            return summary
        watch = dict(getattr(store, "watch", None) or {})
        if not watch.get("enabled", True):
            return summary
        last = watch.get("last_checkin")
        if not last:
            return summary
        now = today or date.today()
        try:
            silent = (now - date.fromisoformat(str(last))).days
        except ValueError:
            return {**summary, "ok": False,
                    "error": f"bad last_checkin {last!r}"}
        summary["silent_days"] = silent
        days = int(watch.get("days", DEFAULT_WATCH_DAYS))
        if silent < days:
            return summary
        if watch.get("nudged_for") == last:
            summary["notified"] = False
            return summary
        body = (f"🕯️ legacy watch: you have been silent for {silent} "
                f"days (window {days}) and have not checked in. "
                "Reply /legacy checkin to reset the watch. Your will "
                f"names {will.executor.name} as executor — they have NOT "
                "been contacted and the sealed body stays sealed: "
                "releasing it needs your vault key, and no key escrow "
                "exists.")
        if notifier is not None:
            notifier.publish("legacy_watch", "legacy watch: check in", body)
            summary["notified"] = True
        summary["body"] = body
        watch["nudged_for"] = last
        store.put_watch(watch)
        return summary
    except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
        return {"ok": False, "silent_days": 0, "notified": False,
                "error": f"legacy watch tick failed: {exc}"}
