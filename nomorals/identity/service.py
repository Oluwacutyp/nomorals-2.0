"""Identity standalone service — one front door over IdentityTracker.

Chat ``/iddocs`` (``identity/chat.py``) already existed; this layer is
what the brain tool (``nomorals/tools/identity_standalone.py``), the
console (``nm iddocs``) and the expiry-reminder job share, so every
surface reads/writes the same durable store
(``<home>/data/identity_documents.sqlite``) through the same code.
It delegates to the existing tracker — no second store, no duplicate
validation: vault-reference-only and owner-only stay enforced by
``documents.py``.

Configuration (all user-configurable, no hard caps):

* ``NM_IDENTITY_MAX_RESULTS`` — result cap for list/expiring/overdue;
  ``0`` (the default) = unlimited.
* ``NM_IDENTITY_REMINDER_LEAD_DAYS`` — how far ahead the reminder job
  (and the default ``expiring`` window) looks. Default 90.
* ``NM_IDENTITY_REMINDER_SPEC`` — scheduler spec for the reminder job.
  Default ``"daily 08:00"``.
* ``NM_IDENTITY_REMINDER_ENABLED`` — ``0``/``false``/``off`` disables
  the reminder job (the registrar then removes any existing job).
* ``NM_IDENTITY_REMINDER_REPEAT_DAYS`` — minimum days between repeat
  reminders for the same document at the same expiry. Default 7;
  ``0`` = remind on every tick (no dedupe). A document that becomes
  overdue, or whose expiry changes (renewed), always re-reminds.

Stdlib + sibling imports only (identity is layer L1), plus the leaf
``core.limits`` cap registry.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from ..core.limits import register_cap
from .documents import DOC_TYPES, IdentityDocument, IdentityTracker

__all__ = [
    "EXPIRY_JOB",
    "EXPIRY_TOOL",
    "IdentityService",
    "doc_buttons",
    "ensure_identity_expiry_job",
    "identity_config",
    "render_documents",
    "render_identity_status",
    "render_renewal",
    "run_identity_expiry_tick_once",
]

EXPIRY_JOB = "identity expiry reminder"
EXPIRY_TOOL = "__identity_expiry_tick__"
_DEFAULT_SPEC = "daily 08:00"
_DEFAULT_LEAD_DAYS = 90.0


# ── config helpers ───────────────────────────────────────────────────

def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    # "nan"/"inf" env values are garbage, never a window.
    return value if math.isfinite(value) else default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    return int(value) if math.isfinite(value) else default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    text = str(raw).strip().lower()
    if text in ("0", "false", "no", "off"):
        return False
    if text in ("1", "true", "yes", "on"):
        return True
    return default  # garbage never launders into on/off


# Registration only (slice 33): identity_config() already reads
# this knob at call time; 0 (the default) = show every result.
register_cap("NM_IDENTITY_MAX_RESULTS", 0, area="identity",
             what="most identity results shown (0 = unlimited)")


def identity_config() -> dict[str, Any]:
    """Effective identity configuration (env over defaults)."""
    return {
        "max_results": max(0, _env_int("NM_IDENTITY_MAX_RESULTS", 0)),
        "reminder_lead_days": max(0.0, _env_float(
            "NM_IDENTITY_REMINDER_LEAD_DAYS", _DEFAULT_LEAD_DAYS)),
        "reminder_spec": (os.environ.get("NM_IDENTITY_REMINDER_SPEC")
                          or _DEFAULT_SPEC).strip() or _DEFAULT_SPEC,
        "reminder_enabled": _env_bool("NM_IDENTITY_REMINDER_ENABLED", True),
        "reminder_repeat_days": max(0.0, _env_float(
            "NM_IDENTITY_REMINDER_REPEAT_DAYS", 7.0)),
    }


def _cap(rows: list[Any], limit: int | None) -> list[Any]:
    """Apply an explicit limit, else the env cap.

    Legacy contract kept exactly: an explicit ``0`` (and the
    env cap ``0``) means unlimited — that is the documented
    knob, not a widening.  Garbage (bool, negative, non-int)
    refuses by name instead of laundering into unlimited.
    """
    if limit is not None and (isinstance(limit, bool)
                              or not isinstance(limit, int)
                              or limit < 0):
        raise ValueError("limit must be a non-negative integer "
                         "(0 = unlimited)")
    effective = limit
    if effective is None:
        effective = identity_config()["max_results"]
    if effective is None or int(effective) <= 0:
        return rows
    return rows[: int(effective)]


def _home_of(context: Any = None, home: Any = None) -> Path | None:
    """NM_HOME seam: explicit home, context home, NM_HOME,
    legacy NOMORALS_HOME — blank/garbage never falls through
    to the current working directory."""
    candidates: list[Any] = [home]
    settings = getattr(context, "settings", None) \
        if context is not None else None
    if settings is not None:
        candidates += [getattr(settings, attr, None) for attr in
                       ("home_path", "home", "workspace_dir")]
    if context is not None:
        candidates.append(getattr(context, "home", None))
    candidates += [os.environ.get("NM_HOME"),
                   os.environ.get("NOMORALS_HOME")]
    for value in candidates:
        if isinstance(value, (str, Path)) and str(value).strip() \
                and "\x00" not in str(value):
            return Path(os.path.expanduser(str(value).strip()))
    return None


def default_db_path(context: Any = None, home: Any = None) -> Path:
    base = _home_of(context, home) or Path(
        os.path.expanduser("~/.nomorals"))
    return base / "data" / "identity_documents.sqlite"


def _parse_expiry(value: Any) -> float:
    """Epoch seconds from a float, an ISO date, or an ISO datetime."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        stamp = float(value)
        if not math.isfinite(stamp) or stamp <= 0:
            raise ValueError(
                "expiry must be YYYY-MM-DD or epoch seconds")
        return stamp
    if not isinstance(value, str):
        raise ValueError(
            "expiry must be YYYY-MM-DD or epoch seconds")
    text = value.strip()
    if not text:
        raise ValueError("expiry is required (YYYY-MM-DD or epoch seconds)")
    try:
        stamp = float(text)
    except ValueError:
        stamp = None
    if stamp is not None:
        if not math.isfinite(stamp) or stamp <= 0:
            raise ValueError(
                "expiry must be YYYY-MM-DD or epoch seconds")
        return stamp
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt).timestamp()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        # The caller value is never echoed back.
        raise ValueError(
            "expiry must be YYYY-MM-DD or epoch seconds") from None


def _doc_dict(doc: IdentityDocument, now: float,
              lead_days: float) -> dict[str, Any]:
    days_left = int((doc.expiry_ts - now) // 86400)
    if doc.expiry_ts < now:
        state = "overdue"
    elif days_left == 0:
        state = "expires_today"
    elif doc.expiry_ts <= now + lead_days * 86400:
        state = "expiring_soon"
    else:
        state = "ok"
    out = doc.to_dict()
    out["expiry_date"] = datetime.fromtimestamp(
        doc.expiry_ts).date().isoformat()
    out["days_left"] = days_left
    out["state"] = state
    return out


# ── service ──────────────────────────────────────────────────────────

class IdentityService:
    """Delegating service over :class:`IdentityTracker` (owner-only)."""

    def __init__(self, tracker: IdentityTracker | None = None, *,
                 db_path: str | Path | None = None,
                 context: Any = None, home: Any = None) -> None:
        self._owns = tracker is None
        if tracker is not None:
            self.tracker = tracker
            self.db_path = getattr(tracker, "db_path", ":memory:")
        else:
            path = Path(db_path) if db_path else default_db_path(context, home)
            if str(path) != ":memory:":
                path.parent.mkdir(parents=True, exist_ok=True)
            self.db_path = str(path)
            self.tracker = IdentityTracker(self.db_path)
        self._reminder_state: dict[str, Any] | None = None

    @classmethod
    def from_context(cls, context: Any = None) -> "IdentityService":
        return cls(context=context)

    def close(self) -> None:
        if self._owns:
            with contextlib.suppress(Exception):
                self.tracker.close()

    def __enter__(self) -> "IdentityService":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    # -- reads ---------------------------------------------------------
    def list(self, owner_id: str | None = None, *,
             limit: int | None = None,
             now: float | None = None) -> list[dict[str, Any]]:
        if owner_id is not None and (not isinstance(owner_id, str)
                                     or not owner_id.strip()):
            raise ValueError("owner_id must be non-blank")
        now = time.time() if now is None else float(now)
        lead = identity_config()["reminder_lead_days"]
        docs = self.tracker.list(
            owner_id.strip() if owner_id else None, owner=True)
        return _cap([_doc_dict(d, now, lead) for d in docs], limit)

    def resolve(self, ref: str, *,
                now: float | None = None) -> dict[str, Any] | None:
        """Exact id, else unique id-prefix, else None (as chat does)."""
        if not isinstance(ref, str) or not ref.strip():
            return None
        ref = ref.strip()
        now = time.time() if now is None else float(now)
        lead = identity_config()["reminder_lead_days"]
        hit = self.tracker.get(ref, owner=True)
        if hit is not None:
            return _doc_dict(hit, now, lead)
        matches = [d for d in self.tracker.list(owner=True)
                   if d.id.startswith(ref)]
        if len(matches) == 1:
            return _doc_dict(matches[0], now, lead)
        return None

    def expiring(self, days: float | None = None, *,
                 limit: int | None = None,
                 now: float | None = None) -> list[dict[str, Any]]:
        now = time.time() if now is None else float(now)
        if days is not None and (isinstance(days, bool)
                                 or not isinstance(days, (int, float))
                                 or not math.isfinite(days)
                                 or days < 0):
            raise ValueError("days must be a number >= 0")
        lead = (identity_config()["reminder_lead_days"]
                if days is None else float(days))
        docs = self.tracker.expiring_within(lead, now=now, owner=True)
        return _cap([_doc_dict(d, now, lead) for d in docs], limit)

    def overdue(self, *, limit: int | None = None,
                now: float | None = None) -> list[dict[str, Any]]:
        now = time.time() if now is None else float(now)
        lead = identity_config()["reminder_lead_days"]
        docs = self.tracker.overdue(now=now, owner=True)
        return _cap([_doc_dict(d, now, lead) for d in docs], limit)

    # -- writes --------------------------------------------------------
    def add(self, doc_type: str, expiry: Any, number_ref: str, *,
            issuing_country: str = "", owner_id: str = "owner",
            notes: str = "", issued: Any = None,
            now: float | None = None) -> dict[str, Any]:
        """Track a document. ``number_ref`` must be a ``vault:`` ref —
        the tracker rejects raw numbers; this layer never sees one."""
        now = time.time() if now is None else float(now)
        for fname, value in (("doc_type", doc_type),
                             ("number_ref", number_ref),
                             ("issuing_country", issuing_country),
                             ("owner_id", owner_id),
                             ("notes", notes)):
            if not isinstance(value, str):
                raise ValueError(f"{fname} must be a string")
        if not owner_id.strip():
            raise ValueError("owner_id must be non-blank")
        if not doc_type.strip():
            raise ValueError(
                "doc_type must be one of " + " | ".join(DOC_TYPES))
        doc = IdentityDocument(
            owner_id=owner_id.strip(),
            doc_type=doc_type.strip().lower(),
            issuing_country=issuing_country,
            number_ref=number_ref,
            expiry_ts=_parse_expiry(expiry),
            issued_ts=(_parse_expiry(issued)
                       if issued is not None else 0.0),
            notes=notes,
        )
        self.tracker.add(doc, owner=True)
        return _doc_dict(doc, now, identity_config()["reminder_lead_days"])

    def renew(self, ref: str, *,
              now: float | None = None) -> dict[str, Any] | None:
        """The renewal checklist for one document (by id or prefix)."""
        doc = self.resolve(ref, now=now)
        if doc is None:
            return None
        steps = self.tracker.renewal_checklist(doc["id"], owner=True)
        return {"document": doc, "checklist": steps}

    def update(self, doc_id: str, *, now: float | None = None,
               **fields: Any) -> dict[str, Any] | None:
        """Update one document's stored fields (owner-only)."""
        now = time.time() if now is None else float(now)
        updated = self.tracker.update(doc_id, owner=True, **fields)
        if updated is None:
            return None
        return _doc_dict(updated, now,
                         identity_config()["reminder_lead_days"])

    def delete(self, doc_id: str) -> bool:
        """Remove one tracked document (owner-only)."""
        return self.tracker.delete(doc_id, owner=True)

    def status(self, *, now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else float(now)
        cfg = identity_config()
        docs = self.list(limit=0, now=now)
        overdue = [d for d in docs if d["state"] == "overdue"]
        soon = [d for d in docs
                if d["state"] in ("expires_today", "expiring_soon")]
        by_type: dict[str, int] = {}
        for d in docs:
            by_type[d["doc_type"]] = by_type.get(d["doc_type"], 0) + 1
        return {
            "ok": True,
            "store": self.db_path,
            "total": len(docs),
            "overdue": len(overdue),
            "expiring_soon": len(soon),
            "by_type": by_type,
            "doc_types": list(DOC_TYPES),
            "next_expiry": (docs[0]["expiry_date"] if docs else None),
            "config": cfg,
            "reminder_job": EXPIRY_JOB,
            "reminder_tool": EXPIRY_TOOL,
        }

    # -- expiry reminders ----------------------------------------------
    def _state_path(self) -> Path | None:
        if not self.db_path or self.db_path == ":memory:":
            return None
        return Path(str(self.db_path) + ".reminders.json")

    def _load_reminder_state(self) -> dict[str, Any]:
        if self._reminder_state is not None:
            return self._reminder_state
        state: dict[str, Any] = {}
        path = self._state_path()
        if path is not None and path.is_symlink():
            raise PermissionError(
                "reminder state is a symlink — refused")
        if path is not None and path.is_file():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
            except (ValueError, OSError) as exc:
                # Corrupt dedupe state is named, never silently
                # emptied into a re-reminder spam.
                raise ValueError(
                    "reminder state is corrupt — named here, "
                    "never silently emptied") from exc
            if not isinstance(loaded, dict):
                raise ValueError(
                    "reminder state is corrupt — named here, "
                    "never silently emptied")
            state = loaded
        self._reminder_state = state
        return state

    def _save_reminder_state(self) -> None:
        path = self._state_path()
        if path is None or self._reminder_state is None:
            return
        if path.is_symlink() or path.parent.is_symlink():
            raise PermissionError(
                "reminder state is a symlink — refused")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self._reminder_state, indent=2),
                        encoding="utf-8")

    def expiry_reminder_payload(
            self, *, now: float | None = None,
            lead_days: float | None = None,
            mark_sent: bool = False) -> dict[str, Any]:
        """What a reminder tick would send right now.

        ``due`` = overdue + expiring within the lead window, minus
        documents already reminded inside the repeat window at the
        same expiry/state (unless ``mark_sent`` records this send).
        Pure probe when ``mark_sent`` is False.
        """
        if not isinstance(mark_sent, bool):
            raise ValueError("mark_sent must be a boolean")
        if lead_days is not None and (
                isinstance(lead_days, bool)
                or not isinstance(lead_days, (int, float))
                or not math.isfinite(lead_days) or lead_days < 0):
            raise ValueError("lead_days must be a number >= 0")
        now = time.time() if now is None else float(now)
        cfg = identity_config()
        lead = cfg["reminder_lead_days"] if lead_days is None else float(lead_days)
        repeat = cfg["reminder_repeat_days"]
        candidates = self.expiring(lead, limit=0, now=now)
        state = self._load_reminder_state()
        due: list[dict[str, Any]] = []
        suppressed: list[str] = []
        for doc in candidates:
            prior = state.get(doc["id"]) or {}
            same = (prior.get("expiry_ts") == doc["expiry_ts"]
                    and prior.get("state") == doc["state"])
            recent = (repeat > 0 and same
                      and now - float(prior.get("reminded_ts") or 0)
                      < repeat * 86400)
            if recent:
                suppressed.append(doc["id"])
            else:
                due.append(doc)
        payload: dict[str, Any] = {
            "ok": True,
            "due": due,
            "due_count": len(due),
            "overdue_count": sum(1 for d in due if d["state"] == "overdue"),
            "expiring_count": sum(1 for d in due if d["state"] != "overdue"),
            "suppressed_ids": suppressed,
            "lead_days": lead,
            "repeat_days": repeat,
            "buttons": doc_buttons(due),
        }
        payload["message"] = render_documents(
            due, title="⏰ identity documents need attention",
            now=now) if due else ""
        if mark_sent and due:
            for doc in due:
                state[doc["id"]] = {
                    "reminded_ts": now,
                    "expiry_ts": doc["expiry_ts"],
                    "state": doc["state"],
                }
            self._save_reminder_state()
        return payload


# ── designed rendering ───────────────────────────────────────────────

def doc_buttons(docs: list[dict[str, Any]]) -> list[dict[str, str]]:
    """One button per displayed document, plus the family actions —
    every button corresponds to the thing on screen."""
    buttons = [
        {"label": f"🔁 Renew {d['doc_type']} ({d['expiry_date']})",
         "command": f"/iddocs renew {d['id']}"}
        for d in docs
    ]
    buttons.append({"label": "⏰ Expiring soon",
                    "command": "/iddocs expiring"})
    buttons.append({"label": "🔴 Overdue", "command": "/iddocs overdue"})
    buttons.append({"label": "🪪 All documents", "command": "/iddocs list"})
    return buttons


def _doc_line(doc: dict[str, Any]) -> str:
    icon = {"overdue": "🔴", "expires_today": "🟠",
            "expiring_soon": "⏰", "ok": "✅"}.get(doc["state"], "🪪")
    if doc["state"] == "overdue":
        when = f"EXPIRED {-doc['days_left']}d ago"
    elif doc["state"] == "expires_today":
        when = "expires today"
    else:
        when = f"{doc['days_left']}d left"
    country = (f" · {doc['issuing_country']}"
               if doc.get("issuing_country") else "")
    return (f"  {icon} {doc['doc_type']}{country} — expires "
            f"{doc['expiry_date']} ({when}) · {doc['number_ref']}\n"
            f"     renew: `/iddocs renew {doc['id']}`")


def render_documents(docs: list[dict[str, Any]], *, title: str,
                     now: float | None = None) -> str:
    """Framed, designed list; each command individually copyable."""
    lines = ["╭─ 🪪 ─────────────────────────────",
             f"│ {title} ({len(docs)})",
             "├──────────────────────────────────"]
    if not docs:
        lines.append("│ nothing here ✅")
        lines.append("│ add one: `/iddocs add passport 2030-01-01 "
                     "vault:passport-main`")
    for doc in docs:
        lines.extend("│" + line for line in _doc_line(doc).splitlines())
    lines.append("├──────────────────────────────────")
    lines.append("│ `/iddocs list` · `/iddocs expiring` · "
                 "`/iddocs overdue`")
    lines.append("╰──────────────────────────────────")
    return "\n".join(lines)


def render_renewal(result: dict[str, Any]) -> str:
    doc = result["document"]
    lines = ["╭─ 🔁 ─────────────────────────────",
             f"│ renewal — {doc['doc_type']} "
             f"(expires {doc['expiry_date']})",
             "├──────────────────────────────────"]
    for step in result["checklist"]:
        lines.append(f"│  {step['order']}. {step['title']}")
        lines.append(f"│     {step['detail']}")
    lines.append("├──────────────────────────────────")
    lines.append("│ track the new one: `/iddocs add "
                 f"{doc['doc_type']} <YYYY-MM-DD> {doc['number_ref']}`")
    lines.append("│ `/iddocs list`")
    lines.append("╰──────────────────────────────────")
    return "\n".join(lines)


def render_identity_status(status: dict[str, Any]) -> str:
    cfg = status["config"]
    lines = ["╭─ 🪪 ─────────────────────────────",
             "│ identity documents — status",
             "├──────────────────────────────────",
             f"│ tracked: {status['total']} · overdue: "
             f"{status['overdue']} · expiring soon: "
             f"{status['expiring_soon']}",
             f"│ next expiry: {status['next_expiry'] or '—'}",
             f"│ store: {status['store']}",
             f"│ reminder: {'on' if cfg['reminder_enabled'] else 'off'}"
             f" · lead {cfg['reminder_lead_days']:.0f}d · "
             f"{cfg['reminder_spec']} · repeat "
             f"{cfg['reminder_repeat_days']:.0f}d",
             f"│ result cap: {cfg['max_results'] or 'unlimited'}",
             "├──────────────────────────────────",
             "│ `/iddocs list` · `/iddocs expiring` · "
             "`/iddocs overdue`",
             "╰──────────────────────────────────"]
    return "\n".join(lines)


# ── scheduled reminder job ───────────────────────────────────────────

def _job_field(job: Any, name: str) -> Any:
    if isinstance(job, dict):
        return job.get(name)
    return getattr(job, name, None)


def _spec_to_unified(spec: str) -> dict[str, Any] | None:
    """Translate an agent-scheduler spec to a unified recurrence."""
    text = (spec or "").strip().lower()
    if text.startswith("daily "):
        clock = text.split()[1] if len(text.split()) > 1 else ""
        try:
            hour, minute = (int(p) for p in clock.split(":")[:2])
        except (TypeError, ValueError):
            return None
        return {"type": "cron", "spec": f"{minute} {hour} * * *"}
    if text.startswith("every "):
        return {"type": "interval", "spec": text}
    parts = text.split()
    if len(parts) in (5, 6):
        return {"type": "cron", "spec": text}
    return None


def ensure_identity_expiry_job(scheduler: Any, *,
                               spec: str | None = None) -> Any:
    """Register the durable expiry-reminder tick. Churn-free.

    Mirror of ``health.drift.ensure_health_drift_job``: one routine
    tool job per scheduler, returned untouched when name+spec already
    match, replaced only when stale. Supports both scheduler shapes
    in the tree: the agent scheduler (``add``/``list_jobs``/``remove``,
    dict or object jobs — the boot shape) and the unified scheduler
    (``add_job``/``list_jobs``/``remove_job``). Disabled via
    ``NM_IDENTITY_REMINDER_ENABLED=0`` removes any existing job.
    Never raises — scheduling is best-effort.
    """
    if scheduler is None:
        return None
    cfg = identity_config()
    wanted = (spec or cfg["reminder_spec"]).strip() or _DEFAULT_SPEC
    try:
        existing = None
        for job in (scheduler.list_jobs() or []):
            if _job_field(job, "name") == EXPIRY_JOB:
                existing = job
                break
        if not cfg["reminder_enabled"]:
            if existing is not None:
                _remove_job(scheduler, existing)
            return None
        if existing is not None:
            job_spec = _job_field(existing, "spec")
            recurrence = _job_field(existing, "recurrence") or {}
            unified_spec = (recurrence.get("spec")
                            if isinstance(recurrence, dict) else None)
            wanted_unified = _spec_to_unified(wanted)
            if job_spec == wanted or (
                    wanted_unified
                    and unified_spec == wanted_unified["spec"]):
                return existing
            _remove_job(scheduler, existing)
        add = getattr(scheduler, "add", None)
        if callable(add):
            try:
                return add(EXPIRY_JOB, wanted, "tool",
                           {"tool": EXPIRY_TOOL, "args": {}},
                           routine=True)
            except TypeError:
                return add(EXPIRY_JOB, wanted, "tool",
                           {"tool": EXPIRY_TOOL, "args": {}})
        add_job = getattr(scheduler, "add_job", None)
        if callable(add_job):
            recurrence = _spec_to_unified(wanted)
            if recurrence is None:
                return None
            # Loaded by dotted name: identity is L1 and the scheduler
            # organ is L4, so a static import would invert the layers
            # (the same dynamic contract the tool registry uses).
            import importlib

            unified = importlib.import_module(
                "nomorals.scheduler.unified_scheduler")
            return add_job(unified.UnifiedJob(
                job_id="identity-expiry-reminder",
                name=EXPIRY_JOB, kind="organ_tick",
                recurrence=recurrence,
                payload={"tool": EXPIRY_TOOL, "args": {}},
                organ="identity"))
        return None
    except Exception:  # noqa: BLE001 - scheduling is best-effort
        return None


def _remove_job(scheduler: Any, job: Any) -> None:
    job_id = (_job_field(job, "id") or _job_field(job, "job_id")
              or _job_field(job, "name"))
    with contextlib.suppress(Exception):
        remove = getattr(scheduler, "remove", None)
        if callable(remove):
            remove(job_id)
            return
        remove_job = getattr(scheduler, "remove_job", None)
        if callable(remove_job):
            remove_job(job_id)


def run_identity_expiry_tick_once(*, context: Any = None,
                                  service: IdentityService | None = None,
                                  tracker: IdentityTracker | None = None,
                                  notifier: Any = None,
                                  now: float | None = None,
                                  lead_days: float | None = None
                                  ) -> dict[str, Any]:
    """One scheduled expiry-reminder pass. Never raises.

    Builds the service on the durable home path when not injected,
    computes the due set (overdue + expiring within the lead window,
    repeat-window dedupe applied), and publishes through ``notifier``
    when one is given and something is due. With no notifier the
    payload itself carries the message + buttons for the caller.
    """
    now = time.time() if now is None else float(now)
    built: IdentityService | None = None
    try:
        if service is None:
            service = (IdentityService(tracker) if tracker is not None
                       else IdentityService.from_context(context))
            built = service
        payload = service.expiry_reminder_payload(
            now=now, lead_days=lead_days)
        notified = False
        if payload["due"] and notifier is not None:
            notifier.publish(
                "identity-expiry",
                title="Identity documents expiring",
                body=payload["message"],
                output_kind="iddocs",
                output_meta={
                    "doc_ids": [d["id"] for d in payload["due"]],
                    "buttons": payload["buttons"],
                })
            notified = True
            # Record the send only once it actually went out.
            service.expiry_reminder_payload(
                now=now, lead_days=lead_days, mark_sent=True)
        return {**payload, "notified": notified}
    except Exception as exc:  # noqa: BLE001 - a bad tick never kills the job
        return {"ok": False,
                "error": f"identity expiry tick failed: {exc}"}
    finally:
        if built is not None:
            built.close()
