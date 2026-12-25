"""Canonical registrar upsert — the one idempotent-registration seam.

Boot registrars used to compare ``list_jobs()``'s *formatted* spec
(``every 300s``, ``cron 0 3 * * *``, ``09:00``) against their declared
form (``every 5m``, ``0 3 * * *``, ``daily 09:00``) with naive ``==``.
The mismatch removed and re-added the job on every boot, destroying
the owner's disable state, routine/blackout/overlap edits, run
history and the ``next_run`` phase.  Name-only registrars had the
opposite bug: a code cadence change never reconciled.

:func:`ensure_job` is the root fix.  On the canonical agent scheduler
it delegates to ``Scheduler.ensure_job`` (in-place upsert by name:
spec/payload/policies reconcile, user state and history survive).
On any duck-typed scheduler (test fakes, other stacks) it emulates
the same contract with canonical spec equivalence, falling back to
remove+add only on a *real* mismatch when no in-place update exists.

This module is a leaf (stdlib + the recurrence canonicalizer) so
low-layer registrars (storage, memory) can import it without pulling
in the agent layer.
"""

from __future__ import annotations

import json
import re
from typing import Any

__all__ = ["canonical_spec", "specs_equivalent", "ensure_job",
           "remove_job_by_name", "USER_PRESERVED_FIELDS"]

#: Policy fields a registrar does NOT own by default: the owner edits
#: these on the live job (``/schedule routine|update``) and a boot
#: re-registration must not stomp them.  A registrar that genuinely
#: owns one passes ``owned_fields={...}`` explicitly.
USER_PRESERVED_FIELDS = frozenset(
    {"routine", "blackout_dates", "overlap_policy", "enabled"})

_UNIT_SECONDS = {
    "s": 1.0, "sec": 1.0, "secs": 1.0, "second": 1.0, "seconds": 1.0,
    "m": 60.0, "min": 60.0, "mins": 60.0, "minute": 60.0,
    "minutes": 60.0, "h": 3600.0, "hr": 3600.0, "hrs": 3600.0,
    "hour": 3600.0, "hours": 3600.0, "d": 86400.0, "day": 86400.0,
    "days": 86400.0, "w": 604800.0, "week": 604800.0, "weeks": 604800.0,
}
_INTERVAL_RE = re.compile(
    r"^(\d+(?:\.\d+)?)\s*([a-z]+)$", re.IGNORECASE)
_TIME_RE = re.compile(r"^(\d{1,2}):(\d{1,2})$")
_TZ_TAIL_RE = re.compile(r"\s*\[([^\]]+)\]\s*$")


def _cron_canonical(expr: str) -> str:
    try:
        from .recurrence import CronSpec

        return CronSpec(expr).expression
    except Exception:  # noqa: BLE001 - unparseable: normalized text
        return " ".join(str(expr).upper().split())


def canonical_spec(spec: Any, *, kind: str | None = None,
                   timezone: str = "") -> tuple:
    """Canonical ``(kind, detail, tz)`` for equivalence comparison.

    Accepts every form a spec appears in: declared (``every 5m``,
    ``daily 09:00 Africa/Lagos``, ``0 3 * * *``, ``cron 0 3 * * *``,
    ``22:00``, ``30m``, ``rrule FREQ=DAILY``), stored detail with its
    ``kind`` (``300``/every, ``09:00``/daily, ``0 3 * * *``/cron),
    and ``list_jobs()`` formatted output (``every 300s``,
    ``09:00 [Africa/Lagos]``).  Unparseable specs canonicalize to
    their normalized text so equality still works textually.
    """
    text = str(spec if spec is not None else "").strip()
    tz = str(timezone or "").strip()
    m = _TZ_TAIL_RE.search(text)
    if m:
        tz = tz or m.group(1).strip()
        text = text[:m.start()].strip()
    low = text.lower()
    # Stored detail + explicit kind.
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
                if int(hh) > 23 or int(mm) > 59:
                    return ("raw", low, tz)  # 99:99 is not a time
                return ("daily", f"{int(hh):02d}:{int(mm):02d}",
                        tz or (parts[1] if len(parts) > 1 else ""))
        elif k == "cron":
            return ("cron", _cron_canonical(text), tz)
        elif k == "rrule":
            return ("rrule", _rrule_canonical(text), tz)
        elif k == "at":
            try:
                return ("at", round(float(text), 3), "")
            except ValueError:
                pass
    if low.startswith("every "):
        return _interval_canonical(text[6:].strip()) or ("raw", low, tz)
    if low.startswith("daily "):
        parts = text[6:].strip().split()
        if parts and _TIME_RE.match(parts[0]):
            hh, mm = parts[0].split(":")
            if int(hh) > 23 or int(mm) > 59:
                return ("raw", low, tz)
            return ("daily", f"{int(hh):02d}:{int(mm):02d}",
                    tz or (parts[1] if len(parts) > 1 else ""))
        return ("raw", low, tz)
    if low.startswith("cron "):
        return ("cron", _cron_canonical(text[5:].strip()), tz)
    if low.startswith("rrule "):
        return ("rrule", _rrule_canonical(text[6:].strip()), tz)
    if low.startswith("at "):
        return ("at", text[3:].strip(), tz)
    if low in ("@daily", "@hourly", "@weekly", "@monthly", "@yearly",
               "@annually", "@midnight"):
        return ("cron", _cron_canonical(text), tz)
    if _TIME_RE.match(text):
        hh, mm = text.split(":")
        if int(hh) > 23 or int(mm) > 59:
            return ("raw", low, tz)
        return ("daily", f"{int(hh):02d}:{int(mm):02d}", tz)
    parts = text.split()
    if len(parts) == 2 and _TIME_RE.match(parts[0]):
        hh, mm = parts[0].split(":")
        if int(hh) > 23 or int(mm) > 59:
            return ("raw", low, tz)
        return ("daily", f"{int(hh):02d}:{int(mm):02d}", tz or parts[1])
    iv = _interval_canonical(text)
    if iv is not None:
        return iv
    if len(parts) == 5:
        return ("cron", _cron_canonical(text), tz)
    if re.match(r"(?i)^(?:RRULE:)?FREQ=", text):
        return ("rrule", _rrule_canonical(text), tz)
    return ("raw", " ".join(low.split()), tz)


def _interval_canonical(text: str) -> tuple | None:
    m = _INTERVAL_RE.match(text.strip())
    if not m:
        return None
    unit = m.group(2).lower()
    if unit not in _UNIT_SECONDS:
        return None
    seconds = float(m.group(1)) * _UNIT_SECONDS[unit]
    if seconds <= 0:
        return None  # every 0 is not an interval
    return ("every", seconds, "")


def _rrule_canonical(text: str) -> str:
    body = text.strip()
    if body.upper().startswith("RRULE:"):
        body = body[6:].strip()
    parts = [p.strip().upper() for p in body.split(";") if p.strip()]
    return ";".join(sorted(parts))


def specs_equivalent(a: Any, b: Any, *, kind_a: str | None = None,
                     kind_b: str | None = None, timezone_a: str = "",
                     timezone_b: str = "") -> bool:
    ca = canonical_spec(a, kind=kind_a, timezone=timezone_a)
    cb = canonical_spec(b, kind=kind_b, timezone=timezone_b)
    if ca == cb:
        return True
    # An unspecified timezone is not a different timezone: a stored
    # row (or duck scheduler) that does not expose its tz must not
    # read as drift against the registrar's declared tz, or the
    # job is removed+re-added on every boot (wave 70). Two named,
    # different timezones still differ.
    return (ca[:2] == cb[:2] and (not ca[2] or not cb[2]))


def _job_field(job: Any, key: str, default: Any = None) -> Any:
    if isinstance(job, dict):
        return job.get(key, default)
    return getattr(job, key, default)


def _find_by_name(scheduler: Any, name: str,
                  on_error: Any = None) -> Any | None:
    try:
        jobs = scheduler.list_jobs() or []
    except Exception as exc:  # noqa: BLE001 - treat as none, but
        # never silently: the registrar's failure ledger hears it
        # through on_error when it supplied one (wave 16: pulse /
        # briefing ensure_* recorded list_jobs/remove failures
        # before the upsert seam swallowed them).
        if on_error is not None:
            on_error("list_jobs", exc)
        return None
    for job in jobs:
        if _job_field(job, "name") == name:
            return job
    return None


def remove_job_by_name(scheduler: Any, name: str) -> int:
    """Remove every job with ``name``; returns how many.  The
    disable-via-config path: turning a feature off in config must
    actually retire its persisted job, not just skip registration."""
    removed = 0
    try:
        jobs = scheduler.list_jobs() or []
    except Exception:  # noqa: BLE001
        return 0
    for job in jobs:
        if _job_field(job, "name") == name:
            job_id = _job_field(job, "id")
            if job_id is not None and scheduler.remove(job_id):
                removed += 1
    return removed


def ensure_job(scheduler: Any, name: str, spec: str, payload_kind: str,
               payload: dict[str, Any], **policies: Any) -> dict[str, Any]:
    """Upsert ``name`` on ``scheduler``; returns a status dict.

    ``status`` is ``created`` | ``updated`` | ``unchanged``; the dict
    also carries ``id``/``name``/``kind``/``next_run`` when known and
    ``already_scheduled`` (status != created) for registrar callers
    that report that shape.  ``owned_fields`` / ``preserve_fields``
    in ``policies`` configure ownership (see USER_PRESERVED_FIELDS).

    Contract note (slice 59): this returns a status *dict*, not the
    stored job object — identity across calls is not promised.  The
    canonical scheduler builds a fresh dict on every return path and
    this duck path returns a copy on every path too (slice 66: the
    unchanged branch used to return the stored row itself, stamping
    ``status``/``already_scheduled`` into storage), so callers must
    compare by ``id``/``status``, never by ``is``.
    """
    if scheduler is None:
        raise ValueError("ensure_job needs a scheduler")
    # Registrar failure-ledger seam: on_error(site, exc) for the
    # failures this duck path absorbs (list_jobs, remove). Popped
    # here so it never reaches the native scheduler as a policy.
    on_error = policies.pop("on_error", None)
    native = getattr(scheduler, "ensure_job", None)
    if callable(native):
        return native(name, spec, payload_kind, payload, **policies)
    # Duck-typed scheduler (fakes / other stacks): same contract.
    owned = policies.pop("owned_fields", None)
    preserve = set(policies.pop("preserve_fields", None) or ())
    existing = _find_by_name(scheduler, name, on_error)
    if existing is None:
        job = scheduler.add(name, spec, payload_kind, payload, **policies)
        out = dict(job) if isinstance(job, dict) else {
            "id": _job_field(job, "id"), "name": name}
        out.setdefault("name", name)
        out.update(status="created", already_scheduled=False,
                   scheduled=True)
        return out
    existing_spec = _job_field(existing, "spec")
    tz = str(policies.get("timezone") or "")
    same_spec = (
        existing_spec is None
        or specs_equivalent(existing_spec, spec,
                            kind_a=_job_field(existing, "kind"),
                            timezone_a=str(
                                _job_field(existing, "timezone") or ""),
                            timezone_b=tz))
    # Policy reconcile where the row exposes the field and the
    # registrar owns it (overlap skip for news/watcher, run cap...).
    owned_set = (set(owned) if owned is not None else
                 (set(policies) - USER_PRESERVED_FIELDS))
    owned_set -= preserve
    updates: dict[str, Any] = {}
    if not same_spec:
        updates["spec"] = spec
    # Payload is registrar-owned truth: same spec + changed payload
    # is an update, not "unchanged" (the old duck path never
    # compared payloads, so a changed tool/args never landed).
    existing_payload = _job_field(existing, "payload", _MISSING)
    if existing_payload is not _MISSING and \
            _job_field(existing, "payload_kind", payload_kind) \
            == payload_kind and not _values_equal(
                existing_payload, payload):
        updates["payload"] = payload
    if _job_field(existing, "payload_kind", payload_kind) != payload_kind:
        updates["payload_kind"] = payload_kind
        updates.setdefault("payload", payload)
    for key in owned_set:
        if key in policies and _job_field(existing, key, _MISSING) \
                is not _MISSING \
                and not _values_equal(_job_field(existing, key),
                                      policies[key]):
            updates[key] = policies[key]
    if not updates:
        if isinstance(existing, dict):
            # Slice 66: return a copy, never the stored row — the
            # status stamp must not leak into storage, and no caller
            # may mutate the row through the returned dict.  Same
            # shape as the create branch (and as the canonical
            # Scheduler's unchanged return: scheduled=False).
            out = dict(existing)
            out.setdefault("name", name)
            out.update(status="unchanged", already_scheduled=True,
                       scheduled=False)
            return out
        return {"id": _job_field(existing, "id"), "name": name,
                "status": "unchanged", "already_scheduled": True}
    update_job = getattr(scheduler, "update_job", None)
    job_id = _job_field(existing, "id")
    if callable(update_job) and job_id is not None:
        job = update_job(job_id, **updates)
        out = dict(job) if isinstance(job, dict) else {"id": job_id}
        out.setdefault("name", name)
        out.update(status="updated", already_scheduled=True,
                   changed=sorted(updates))
        return out
    # Interval retime in place when the stack offers it: id,
    # history and the owner's enabled state all survive.
    set_interval = getattr(scheduler, "set_interval", None)
    want = canonical_spec(spec)
    have = canonical_spec(existing_spec,
                          kind=_job_field(existing, "kind"))
    if (set(updates) == {"spec"} and want[0] == have[0] == "every"
            and callable(set_interval) and job_id is not None):
        set_interval(job_id, float(want[1]))
        return {"id": job_id, "name": name, "spec": spec,
                "status": "updated", "already_scheduled": True,
                "changed": ["spec"],
                "enabled": bool(_job_field(existing, "enabled", True))}
    # Overlap-policy-only reconcile in place when the stack offers
    # it (wave-39: the arena researcher's persisted concurrent row
    # must land on skip without remove+add destroying history).
    set_overlap = getattr(scheduler, "set_overlap_policy", None)
    if (set(updates) == {"overlap_policy"}
            and callable(set_overlap) and job_id is not None):
        set_overlap(job_id, updates["overlap_policy"])
        out = dict(existing) if isinstance(existing, dict) else {
            "id": job_id}
        out.setdefault("name", name)
        out.update(status="updated", already_scheduled=True,
                   changed=["overlap_policy"],
                   overlap_policy=updates["overlap_policy"])
        return out
    # Last resort for a stack with no in-place update: replace only
    # on a real mismatch (never on formatting differences).  A
    # remove that raises (broken delete path) must not veto the
    # replacement: the stale row stays, the new spec still lands —
    # the pre-ensure_job registrars behaved exactly this way.
    remove_failed = False
    if job_id is not None:
        try:
            scheduler.remove(job_id)
        except Exception as exc:  # noqa: BLE001 - see above
            remove_failed = True
            if on_error is not None:
                on_error("remove", exc)
    job = scheduler.add(name, spec, payload_kind, payload, **policies)
    out = dict(job) if isinstance(job, dict) else {
        "id": _job_field(job, "id"), "name": name}
    out.setdefault("name", name)
    out.setdefault("spec", spec)
    out.update(status="updated", already_scheduled=True,
               changed=sorted(updates))
    if remove_failed:
        out["remove_failed"] = True
    if _job_field(existing, "enabled", True) is False:
        # Owner stop is sticky: a cadence change in code/config
        # never switches a disabled job back on.
        set_enabled = getattr(scheduler, "set_enabled", None)
        new_id = out.get("id")
        if callable(set_enabled) and new_id is not None:
            try:
                set_enabled(new_id, False)
            except Exception:  # noqa: BLE001 - best effort
                pass
        out["enabled"] = False
    return out


class _Missing:
    pass


_MISSING = _Missing()


def _values_equal(a: Any, b: Any) -> bool:
    if isinstance(a, (list, tuple)) or isinstance(b, (list, tuple)):
        return list(a or []) == list(b or [])
    if isinstance(a, bool) or isinstance(b, bool):
        return bool(a) == bool(b)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return float(a) == float(b)
    if isinstance(a, str) and a.startswith("["):
        try:
            return json.loads(a) == b
        except (ValueError, TypeError):
            pass
    return a == b


def is_canonical_scheduler(scheduler: Any) -> bool:
    """True for the canonical agent scheduler (ensure_job/add tool
    payloads), False for legacy-shaped schedulers (schedule_cron
    actions — seam retired wave 16, detection kept so a stray
    legacy object is refused, never silently used) and for
    None/garbage."""
    if scheduler is None:
        return False
    if callable(getattr(scheduler, "ensure_job", None)):
        return True
    return (callable(getattr(scheduler, "add", None))
            and not callable(getattr(scheduler, "schedule_cron", None)))
