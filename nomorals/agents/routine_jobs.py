"""Shared registrar for routine scheduler tick jobs.

One idempotent upsert used by the channel-heartbeat and
economy-claim registrars (and shaped for the other ``ensure_*``
registrars to adopt).  The contract, learned from the scheduler
round: a boot re-registration must never churn — comparing a
declared ``every 1m`` against ``list_jobs()``'s formatted
``every 60s`` with naive ``==`` removed and re-added the job on
every boot, destroying the owner's disable state, run history
and next-run phase.

Resolution order:

1. ``nomorals.scheduler.ensure.ensure_job`` when that module is
   present (feat/scheduler) — the canonical upsert owns the
   reconciliation there.
2. A local spec-normalizing upsert on the main-era scheduler:
   equivalent specs (``every 1m`` == ``every 60s`` == ``60``)
   return the existing job untouched (enabled state, id and
   phase preserved); a real cadence change uses ``set_interval``
   in place when both specs are intervals, and only otherwise
   falls back to remove+add — re-applying the owner's disabled
   state to the replacement so a cadence change never silently
   re-enables a job the owner turned off.
"""
from __future__ import annotations

import contextlib
import os
import re
from typing import Any

_UNIT_SECONDS = {
    "s": 1.0, "sec": 1.0, "secs": 1.0, "second": 1.0,
    "seconds": 1.0, "m": 60.0, "min": 60.0, "mins": 60.0,
    "minute": 60.0, "minutes": 60.0, "h": 3600.0, "hr": 3600.0,
    "hrs": 3600.0, "hour": 3600.0, "hours": 3600.0, "d": 86400.0,
    "day": 86400.0, "days": 86400.0, "w": 604800.0,
    "week": 604800.0, "weeks": 604800.0,
}
_INTERVAL_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*([a-z]+)$",
                          re.IGNORECASE)
_TIME_RE = re.compile(r"^(\d{1,2}):(\d{1,2})$")
_OFF_WORDS = ("", "0", "off", "none", "disabled", "disable",
              "never", "false", "no")


def canonical_spec(spec: Any, *, kind: str | None = None,
                   timezone: str = "") -> tuple:
    """Canonical ``(kind, detail, tz)`` for equivalence checks.

    Accepts declared forms (``every 1m``, ``daily 09:00``,
    ``cron 0 3 * * *``), ``list_jobs()`` formatted forms
    (``every 60s``, ``09:00 [Africa/Lagos]``) and stored detail
    with its ``kind`` (``60``/every).  Unparseable specs
    canonicalize to normalized text so equality still works."""
    text = str(spec if spec is not None else "").strip()
    tz = str(timezone or "").strip()
    m = re.search(r"\s*\[([^\]]+)\]\s*$", text)
    if m:
        tz = tz or m.group(1).strip()
        text = text[:m.start()].strip()
    low = text.lower()
    if kind:
        k = str(kind).strip().lower()
        if k == "every":
            try:
                return ("every", float(text), "")
            except ValueError:
                pass
        elif k == "daily":
            parts = text.split()
            if parts and _TIME_RE.match(parts[0]):
                hh, mm = parts[0].split(":")
                return ("daily", f"{int(hh):02d}:{int(mm):02d}",
                        tz or (parts[1] if len(parts) > 1 else ""))
        elif k in ("cron", "rrule", "at"):
            body = text[5:].strip() if low.startswith(k + " ") \
                else text
            return (k, " ".join(body.upper().split()), tz)
    if low.startswith("every "):
        return _interval(text[6:].strip()) or ("raw", low, tz)
    if low.startswith("daily "):
        parts = text[6:].strip().split()
        if parts and _TIME_RE.match(parts[0]):
            hh, mm = parts[0].split(":")
            return ("daily", f"{int(hh):02d}:{int(mm):02d}",
                    tz or (parts[1] if len(parts) > 1 else ""))
        return ("raw", low, tz)
    for prefix in ("cron ", "rrule ", "at "):
        if low.startswith(prefix):
            return (prefix.strip(),
                    " ".join(text[len(prefix):].upper().split()),
                    tz)
    if _TIME_RE.match(text):
        hh, mm = text.split(":")
        return ("daily", f"{int(hh):02d}:{int(mm):02d}", tz)
    parts = text.split()
    if len(parts) == 2 and _TIME_RE.match(parts[0]):
        hh, mm = parts[0].split(":")
        return ("daily", f"{int(hh):02d}:{int(mm):02d}",
                tz or parts[1])
    iv = _interval(text)
    if iv is not None:
        return iv
    if len(parts) == 5:
        return ("cron", " ".join(text.upper().split()), tz)
    return ("raw", " ".join(low.split()), tz)


def _interval(text: str) -> tuple | None:
    m = _INTERVAL_RE.match(text.strip())
    if not m:
        return None
    unit = m.group(2).lower()
    if unit not in _UNIT_SECONDS:
        return None
    return ("every", float(m.group(1)) * _UNIT_SECONDS[unit], "")


def specs_equivalent(a: Any, b: Any, *, kind_a: str | None = None,
                     kind_b: str | None = None) -> bool:
    return (canonical_spec(a, kind=kind_a)
            == canonical_spec(b, kind=kind_b))


def parse_cadence(value: Any, *, default: str) -> str | None:
    """Resolve a configured cadence to a scheduler spec, or
    ``None`` when the owner turned it off (``0``/``off``/…).

    Accepts ``every 2m``, a bare interval (``2m``, ``90s``), a
    bare number of seconds (``120``), and the off words.  An
    unparseable value falls back to ``default`` — a typo in a
    cadence knob must not silently kill (or invent) a clock;
    callers surface the resolved spec in their summary."""
    if value is None:
        return default
    if isinstance(value, (int, float)):
        seconds = float(value)
        if seconds <= 0:
            return None
        return f"every {int(seconds)}s"
    text = str(value).strip().lower()
    if text in _OFF_WORDS:
        return None
    if text.isdigit():
        return None if int(text) <= 0 else f"every {text}s"
    canon = canonical_spec(text)
    if canon[0] == "every" and canon[1] > 0:
        return f"every {int(canon[1])}s"
    if canon[0] in ("daily", "cron", "rrule"):
        return str(value).strip()
    return default


def cadence_from_env(env_var: str, *, default: str) -> str | None:
    """Cadence from an environment knob, else ``default``."""
    raw = os.environ.get(env_var)
    if raw is None or not str(raw).strip():
        return default
    return parse_cadence(raw, default=default)


def _field(job: Any, key: str, default: Any = None) -> Any:
    if isinstance(job, dict):
        return job.get(key, default)
    return getattr(job, key, default)


def find_job(scheduler: Any, name: str) -> Any | None:
    try:
        jobs = scheduler.list_jobs() or []
    except Exception:  # noqa: BLE001 - unreadable: treat as none
        return None
    for job in jobs:
        if _field(job, "name") == name:
            return job
    return None


def remove_job_by_name(scheduler: Any, name: str) -> int:
    """Retire every job called ``name`` (the honest off switch:
    turning a cadence off removes its persisted job, it does not
    merely skip re-registering it)."""
    removed = 0
    try:
        jobs = scheduler.list_jobs() or []
    except Exception:  # noqa: BLE001
        return 0
    for job in jobs:
        if _field(job, "name") == name:
            job_id = _field(job, "id")
            if job_id is not None:
                with contextlib.suppress(Exception):
                    if scheduler.remove(job_id):
                        removed += 1
    return removed


def ensure_routine_job(scheduler: Any, name: str, spec: str,
                       tool: str, *, routine: bool = True,
                       args: dict[str, Any] | None = None
                       ) -> dict[str, Any] | None:
    """Idempotently register one routine tool job.  Returns a
    status dict (``created`` | ``updated`` | ``unchanged``) or
    None when there is no scheduler / registration failed —
    best-effort, never raises (boot must not die on a tick)."""
    if scheduler is None:
        return None
    payload = {"tool": tool, "args": dict(args or {})}
    # feat/scheduler's canonical upsert, when present, owns this.
    try:
        from ..scheduler.ensure import ensure_job
    except Exception:  # noqa: BLE001 - main-era: local upsert
        ensure_job = None  # type: ignore[assignment]
    if ensure_job is not None:
        try:
            out = ensure_job(scheduler, name, spec, "tool",
                             payload, routine=routine)
            if isinstance(out, dict):
                out.setdefault("name", name)
                out.setdefault("spec", spec)
                return out
            return {"name": name, "spec": spec,
                    "status": "unchanged"}
        except Exception:  # noqa: BLE001 - fall through to local
            pass
    try:
        existing = find_job(scheduler, name)
        if existing is None:
            job = scheduler.add(name, spec, "tool", payload,
                                routine=routine)
            out = dict(job) if isinstance(job, dict) else {
                "id": _field(job, "id")}
            out.update(name=name, spec=spec, status="created",
                       already_scheduled=False)
            return out
        existing_spec = _field(existing, "spec")
        if existing_spec is None or specs_equivalent(
                existing_spec, spec,
                kind_a=_field(existing, "kind")):
            # Equivalent: return as-is.  Enabled state, id, run
            # history and next-run phase are the owner's — a
            # boot registrar never churns them.
            out = dict(existing) if isinstance(existing, dict) \
                else {"id": _field(existing, "id")}
            out.update(name=name, status="unchanged",
                       already_scheduled=True)
            return out
        job_id = _field(existing, "id")
        was_enabled = _field(existing, "enabled", True)
        # Real cadence change between intervals: retime in place
        # (id/history/enabled all survive).
        want = canonical_spec(spec)
        have = canonical_spec(existing_spec,
                              kind=_field(existing, "kind"))
        set_interval = getattr(scheduler, "set_interval", None)
        if want[0] == have[0] == "every" \
                and callable(set_interval) and job_id is not None:
            with contextlib.suppress(Exception):
                set_interval(job_id, float(want[1]))
                out = {"id": job_id, "name": name, "spec": spec,
                       "status": "updated",
                       "already_scheduled": True,
                       "enabled": bool(was_enabled)}
                return out
        if job_id is not None:
            with contextlib.suppress(Exception):
                scheduler.remove(job_id)
        job = scheduler.add(name, spec, "tool", payload,
                            routine=routine)
        out = dict(job) if isinstance(job, dict) else {
            "id": _field(job, "id")}
        out.update(name=name, spec=spec, status="updated",
                   already_scheduled=True)
        if was_enabled is False:
            # The owner had this clock off; a cadence change in
            # code/config does not switch it back on.
            set_enabled = getattr(scheduler, "set_enabled", None)
            new_id = out.get("id")
            if callable(set_enabled) and new_id is not None:
                with contextlib.suppress(Exception):
                    set_enabled(new_id, False)
            out["enabled"] = False
        return out
    except Exception:  # noqa: BLE001 - scheduling is best-effort
        return None
