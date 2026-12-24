"""Scheduler binding for the HomeHub heartbeat (wave 28 integrator).

Wave 28 built ``HomeHub.tick()`` (sun-feed refresh, presence-silence
transitions, time/sun/presence routines for the current minute) and
the energy ingest sweep, callable from chat/CLI/tool — but nothing
called them on a clock, so routines fired only when someone typed
``tick``.  This is the registrar + tick body, shaped like the arena
tick binding:

* one durable routine job (``home tick``, default ``every 1m`` —
  routines are minute-granular and the energy poller's own default
  interval is 60s; cadence configurable via ``NM_HOME_TICK_CADENCE``,
  ``0``/``off`` retires the job honestly);
* the job payload is the scheduler-internal ``__home_tick__`` tool
  (bound in ``nomorals/tools/autonomy.py``), whose body is
  :func:`run_home_tick_tool` here;
* one firing = one hub tick + one energy sweep.  The sweep is the
  poller's ``poll_once`` (reads only, gate never consulted, named
  skips/errors) — not the daemon thread, so the scheduler stays the
  one clock and a restart loses nothing.  ``energy start`` remains
  available for a tighter-than-scheduler loop.
* Idempotent by name through the canonical ``ensure_job`` upsert:
  boot re-registration reconciles in place and preserves an owner's
  disable.  Never raises at boot; failures come back named.

The hub itself is resolved through the smarthome tool's composed
hub (``tools.smarthome._get_hub`` — the same hub chat/CLI/tool
drive, sharing the owner's control gate), so the tick can never
actuate through a second, ungated composition.  Tests inject a
fake-backend hub via ``init_home_hub`` or pass ``hub=`` directly.
"""
from __future__ import annotations

import os
from typing import Any

__all__ = [
    "HOME_TICK_JOB", "HOME_TICK_TOOL", "HOME_TICK_SPEC",
    "CADENCE_ENV", "ensure_home_jobs", "run_home_tick_tool",
]

HOME_TICK_JOB = "home tick"
HOME_TICK_TOOL = "__home_tick__"
HOME_TICK_SPEC = "every 1m"
CADENCE_ENV = "NM_HOME_TICK_CADENCE"

_OFF_WORDS = ("", "0", "off", "none", "disabled", "disable",
              "never", "false", "no")


def _cadence(spec: Any = None) -> str | None:
    """Resolved spec, or None when the owner turned the tick off.

    Explicit ``spec`` > ``NM_HOME_TICK_CADENCE`` > ``every 1m``.
    A bare number is minutes (``5`` -> ``every 5m``); anything else
    passes through as a scheduler spec (``every 30s``, cron, ...).
    """
    raw = str(spec if spec is not None
              else os.environ.get(CADENCE_ENV) or "").strip()
    if spec is None and not raw:
        return HOME_TICK_SPEC
    if raw.lower() in _OFF_WORDS:
        return None
    if raw.replace(".", "", 1).isdigit():
        minutes = float(raw)
        return None if minutes <= 0 else f"every {raw}m"
    return raw


def ensure_home_jobs(scheduler: Any, *, spec: Any = None,
                     dry_run: bool = False) -> dict[str, Any]:
    """Register (or dry-run / retire) the home tick job.

    Call beside the other ``ensure_*_jobs`` boot calls with the
    scheduler.  No scheduler = named ``ok: False``, never a boot
    crash; cadence off = the job is removed by name so a retired
    tick does not keep firing from a stale registration.
    """
    resolved = _cadence(spec)
    plan = {"name": HOME_TICK_JOB, "spec": resolved,
            "tool": HOME_TICK_TOOL}
    if dry_run:
        return {"ok": True, "dry_run": True, "jobs": [plan]}
    if scheduler is None:
        return {"ok": False, "reason": "no_scheduler",
                "dry_run": False, "jobs": [plan]}
    try:
        if resolved is None:
            removed = _remove_by_name(scheduler, HOME_TICK_JOB)
            return {"ok": True, "dry_run": False,
                    "jobs": [{**plan, "status": "disabled",
                              "enabled": False,
                              "removed": removed}]}
        from ...scheduler.ensure import ensure_job
        job = ensure_job(
            scheduler, HOME_TICK_JOB, resolved, "tool",
            {"tool": HOME_TICK_TOOL, "args": {"action": "tick"}},
            routine=True)
        return {"ok": True, "dry_run": False,
                "jobs": [{**plan,
                          "status": job.get("status"),
                          "job_id": job.get("id"),
                          "already_scheduled":
                              job.get("status") != "created",
                          "enabled": job.get("enabled", True)}]}
    except Exception as exc:  # noqa: BLE001 - boot never sinks
        return {"ok": False, "dry_run": False, "jobs": [plan],
                "error": f"{type(exc).__name__}: {exc}"[:300]}


def _remove_by_name(scheduler: Any, name: str) -> bool:
    """Remove every job called ``name``; True when one went."""
    removed = False
    try:
        rows = scheduler.list_jobs() or []
    except Exception:  # noqa: BLE001 - best-effort retire
        return False
    for row in rows:
        row_name = (row.get("name") if isinstance(row, dict)
                    else getattr(row, "name", ""))
        if str(row_name or "") != name:
            continue
        row_id = (row.get("id") if isinstance(row, dict)
                  else getattr(row, "id", None))
        for verb, arg in (("remove", row_id), ("remove", name),
                          ("delete", row_id), ("cancel", row_id)):
            fn = getattr(scheduler, verb, None)
            if fn is None or arg is None:
                continue
            try:
                fn(arg)
                removed = True
                break
            except Exception:  # noqa: BLE001 - try next shape
                continue
    return removed


def run_home_tick_tool(context: Any = None, *,
                       action: str = "tick",
                       hub: Any = None,
                       now: float | None = None) -> dict[str, Any]:
    """The ``__home_tick__`` scheduler tool body.

    ``action``: ``tick`` (hub tick + energy sweep), ``energy``
    (sweep only), ``routines`` (tick only).  Never raises: a
    scheduler job that throws is a job that stops being trusted —
    each half reports its own named failure and the other half
    still runs (a jammed meter must not stop sunset routines; a
    routine error must not stop energy ingest).
    """
    verb = str(action or "tick").strip().lower()
    out: dict[str, Any] = {"ok": True, "tool": HOME_TICK_TOOL,
                           "action": verb}
    try:
        if hub is None:
            from ...tools.smarthome import _get_hub
            hub = _get_hub()
    except Exception as exc:  # noqa: BLE001 - named, not raised
        return {**out, "ok": False,
                "error": f"home hub unavailable: "
                         f"{type(exc).__name__}: {exc}"[:300]}
    if verb in ("tick", "routines"):
        try:
            out["tick"] = hub.tick(now=now)
        except Exception as exc:  # noqa: BLE001 - named half-failure
            out["ok"] = False
            out["tick_error"] = f"{type(exc).__name__}: {exc}"[:300]
    if verb in ("tick", "energy"):
        try:
            out["energy"] = hub.poll_energy()
        except Exception as exc:  # noqa: BLE001 - named half-failure
            out["ok"] = False
            out["energy_error"] = f"{type(exc).__name__}: {exc}"[:300]
    if verb not in ("tick", "routines", "energy"):
        out["ok"] = False
        out["error"] = f"unknown home tick action {verb!r}"
    return out
