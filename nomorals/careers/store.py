"""The career pipeline store — applications, stages, next actions.

The careers goal class (WS2) is measured by an *application
pipeline* (``application_pipeline`` in the class registry), and
until this module there was no pipeline to measure: careers was
the one owner-named class with no organ at all.  This store is
that organ's memory — the owner's own job hunt, personal-first:
target companies and roles, every application with its stage,
an append-only stage history (when it moved is a fact, never
rewritten), notes, and the next action with its due date.

Persistence follows the finance savings store
(:mod:`nomorals.finance.goals`) — the repo's shape model for a
personal tracker: one JSON file, read through the storeguard
family guard (unreadable bytes are quarantined and saves then
refuse rather than overwriting them), written atomically via a
tmp file + replace.  The store lives at ``<home>/careers/
applications.json`` (see :func:`careers_path`, the
``finance_paths`` pattern).

Stage vocabulary: no application-stage vocabulary existed in the
repo (``matching``'s "shortlist" is candidate ranking, a different
thing), so the funnel adopts the WS2 census's own naming —
saved → applied → screen → interview → offer — with the census's
terminal "closed" split into its three real outcomes (accepted /
rejected / withdrawn): a single "closed" would hide whether the
pipeline succeeded, and the provider's measured % turns on that
distinction.  Moves between non-terminal stages are free (real
pipelines skip and regress; the append-only history records what
actually happened); a terminal application does not move again —
retrying a closed application is a NEW application.
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from functools import wraps
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger
from ..core.storeguard import StoreUnreadableError, read_json_file

_log = get_logger("nomorals.careers")

# One lock per store path, shared across instances in this process:
# parallel lanes adding/moving applications at once must lose
# nothing (load-modify-save is one critical section).
_PATH_LOCKS: dict[str, threading.RLock] = {}
_PATH_LOCKS_GUARD = threading.Lock()


def _path_lock(path: Path) -> threading.RLock:
    key = str(path.resolve()) if path.parent.exists() else str(path)
    with _PATH_LOCKS_GUARD:
        return _PATH_LOCKS.setdefault(key, threading.RLock())

__all__ = [
    "ACTIVE_STAGES",
    "FUNNEL_STAGES",
    "STAGES",
    "STAGE_PROGRESS",
    "STALE_DAYS",
    "TERMINAL_STAGES",
    "Application",
    "CareerError",
    "CareerStore",
    "careers_path",
]

#: The stage funnel, in order.  ``accepted`` continues the funnel
#: past ``offer``; ``rejected`` / ``withdrawn`` close it sideways.
STAGES: tuple[str, ...] = (
    "saved", "applied", "screen", "interview", "offer",
    "accepted", "rejected", "withdrawn",
)

#: Stages on the success path, in funnel order (for progress
#: weights and "reached at least" computations).
FUNNEL_STAGES: tuple[str, ...] = (
    "saved", "applied", "screen", "interview", "offer", "accepted",
)

#: Stages where the application is still live.
ACTIVE_STAGES: tuple[str, ...] = (
    "saved", "applied", "screen", "interview", "offer",
)

#: Stages that end the application; it never moves again.
TERMINAL_STAGES: tuple[str, ...] = ("accepted", "rejected", "withdrawn")

#: Measured pipeline progress per stage — the provider's weights.
#: A saved application is intent (10); submitting is the first
#: real step (30); each funnel stage is worth 20; an accepted
#: offer is the whole pipeline (100).  A rejected/withdrawn
#: application measures 0 for a goal linked to it — it closed
#: without succeeding, and the reading says so in its headline.
STAGE_PROGRESS: dict[str, float] = {
    "saved": 10.0,
    "applied": 30.0,
    "screen": 50.0,
    "interview": 70.0,
    "offer": 90.0,
    "accepted": 100.0,
    "rejected": 0.0,
    "withdrawn": 0.0,
}

#: An active application with no next action scheduled and no
#: activity for this many days is stale — the board calls it out
#: instead of listing it silently.
STALE_DAYS = 14


class CareerError(ValueError):
    """A pipeline operation refused in words (bad stage, closed
    application, unknown application).  A ValueError so surfaces
    handle it like the goal store's input errors."""


def careers_path(settings: Any = None) -> Path:
    """The pipeline store path, honoring the runtime settings home.

    Mirrors :func:`nomorals.finance.budgets.finance_paths`: the
    settings home when one is in force, else ``~/.nomorals``.
    """
    if settings is not None:
        home = getattr(settings, "home_path", None) or getattr(
            settings, "home", None)
        if home is not None:
            return Path(home) / "careers" / "applications.json"
    # NM_HOME is the system-wide data-home override (config layer,
    # department learning, failure store all honour it); the careers
    # store ignoring it wrote to the real home under isolated runs.
    raw = (os.environ.get("NM_HOME") or "").strip()
    home = Path(raw).expanduser() if raw else Path.home() / ".nomorals"
    return home / "careers" / "applications.json"


def _as_float_or_none(value: Any) -> float | None:
    """Numeric field or None; 0 is a real timestamp, not absence,
    and a corrupt string must not crash the whole store read."""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


@dataclass
class Application:
    """One application in the pipeline.

    ``history`` is append-only: every stage the application has
    occupied, with when and an optional note.  The current stage
    is the last entry's stage (mirrored on ``stage`` for cheap
    reads); the history is the audit trail the provider's
    "reached at least applied" arithmetic reads.
    """

    id: str
    company: str
    role: str
    stage: str = "saved"
    source: str = ""          # where the opening was found
    link: str = ""            # the posting / application URL
    history: list[dict[str, Any]] = field(default_factory=list)
    notes: list[dict[str, Any]] = field(default_factory=list)
    next_action: str = ""
    next_action_due: float | None = None
    cv_artifact_id: str = ""  # an artifact-store id (the CV sent)
    created_at: float = 0.0
    updated_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "company": self.company,
            "role": self.role,
            "stage": self.stage,
            "source": self.source,
            "link": self.link,
            "history": list(self.history),
            "notes": list(self.notes),
            "next_action": self.next_action,
            "next_action_due": self.next_action_due,
            "cv_artifact_id": self.cv_artifact_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Application:
        history = [dict(h) for h in data.get("history") or []
                   if isinstance(h, dict)]
        stage = str(data.get("stage", "saved") or "saved")
        if stage not in STAGES:
            stage = "saved"
        # History is the audit truth: if the mirrored stage field
        # diverged from the last history entry, history wins.
        if history and history[-1].get("stage") in STAGES:
            stage = str(history[-1]["stage"])
        return cls(
            id=str(data.get("id", "")),
            company=str(data.get("company", "")),
            role=str(data.get("role", "")),
            stage=stage,
            source=str(data.get("source", "") or ""),
            link=str(data.get("link", "") or ""),
            history=history,
            notes=[dict(n) for n in data.get("notes") or []
                   if isinstance(n, dict)],
            next_action=str(data.get("next_action", "") or ""),
            next_action_due=_as_float_or_none(
                data.get("next_action_due")),
            cv_artifact_id=str(data.get("cv_artifact_id", "") or ""),
            created_at=_as_float_or_none(data.get("created_at")) or 0.0,
            updated_at=_as_float_or_none(data.get("updated_at")) or 0.0,
        )

    # ── derived facts ────────────────────────────────────────────
    def reached_rank(self) -> int:
        """Highest funnel rank this application has EVER reached.

        From the append-only history, not the current stage: an
        application rejected after interviewing still *reached*
        the interview stage, and an application that was applied
        then withdrawn was still submitted.
        """
        best = FUNNEL_STAGES.index(self.stage) \
            if self.stage in FUNNEL_STAGES else -1
        for entry in self.history:
            stage = entry.get("stage")
            if stage in FUNNEL_STAGES:
                best = max(best, FUNNEL_STAGES.index(stage))
        return best

    def reached(self, stage: str) -> bool:
        """Whether the application ever reached ``stage`` or beyond."""
        return self.reached_rank() >= FUNNEL_STAGES.index(stage)

    def stage_since(self) -> float:
        """When the current stage began (last history entry)."""
        if self.history:
            try:
                return float(self.history[-1].get("at") or 0.0)
            except (TypeError, ValueError):
                return self.updated_at
        return self.created_at

    @property
    def closed(self) -> bool:
        return self.stage in TERMINAL_STAGES


def _locked(fn):
    """Serialize one whole store operation on the per-path lock."""
    @wraps(fn)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return fn(self, *args, **kwargs)
    return wrapper


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    """Unique tmp + fsync + replace + dir fsync (durable, and
    concurrent writers never collide on one shared tmp name)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:12]}.tmp")
    try:
        with tmp.open("w", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, indent=1, ensure_ascii=False))
            fh.flush()
            os.fsync(fh.fileno())
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    try:
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


class CareerStore:
    """Persistent application registry.  JSON file, finance-shape."""

    def __init__(self, path: str | Path | None = None) -> None:
        if path is None:
            path = careers_path()
        self.path = Path(path)
        #: Set when the last _load found the file unreadable; while
        #: set, _save refuses rather than overwriting the quarantined
        #: bytes with an empty-image rewrite (data-loss family guard,
        #: the finance GoalStore precedent).
        self._unreadable: BaseException | None = None
        self._lock = _path_lock(self.path)
        #: True when the last load recovered from the .bak copy.
        self.recovered_from_backup = False
        #: (mtime_ns, size) → parsed applications cache: board/
        #: funnel/doctor reads stop re-parsing the whole file per
        #: call; any external write invalidates by fingerprint.
        self._cache_key: tuple[int, int] | None = None
        self._cache_apps: dict[str, dict[str, Any]] | None = None

    # ── persistence ──────────────────────────────────────────────
    def _backup_path(self) -> Path:
        return self.path.with_suffix(self.path.suffix + ".bak")

    def _load(self) -> dict[str, dict[str, Any]]:
        """Applications map, fingerprint-cached (see __init__)."""
        try:
            stat = self.path.stat()
            key = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            key = None
        if key is not None and key == self._cache_key \
                and self._cache_apps is not None:
            return {k: dict(v) for k, v in self._cache_apps.items()}
        apps = self._load_uncached()
        if key is not None and self._unreadable is None:
            self._cache_key = key
            self._cache_apps = {k: dict(v) for k, v in apps.items()}
        return apps

    def _load_uncached(self) -> dict[str, dict[str, Any]]:
        data, exc = read_json_file(
            self.path, site="careers.store._load", logger=_log)
        if exc is not None:
            bak_data, bak_exc = read_json_file(
                self._backup_path(), site="careers.store._load.bak",
                logger=_log)
            if bak_exc is None and isinstance(bak_data, dict):
                apps = bak_data.get("applications")
                if isinstance(apps, dict):
                    self._unreadable = None
                    self.recovered_from_backup = True
                    _log.warning(
                        "career store %s unreadable (%s); recovered "
                        "%d applications from backup",
                        self.path, exc, len(apps))
                    try:
                        _atomic_write_json(self.path, {
                            "version": 1, "applications": apps})
                    except OSError:
                        pass
                    return apps
            self._unreadable = exc
            return {}
        if data is not None:
            # A real parse heals the flag.  A missing file does NOT:
            # its absence may be our own quarantine, so only a fresh
            # instance (or a restored file) restarts this store.
            self._unreadable = None
            apps = data.get("applications")
            return apps if isinstance(apps, dict) else {}
        return {}

    def _save(self, apps: dict[str, dict[str, Any]]) -> None:
        unreadable = getattr(self, "_unreadable", None)
        if unreadable is not None:
            raise StoreUnreadableError(
                f"career store {self.path} is unreadable "
                f"({unreadable}); original bytes quarantined to "
                f"{self.path.name}.corrupt — refusing to overwrite them")
        payload = {"version": 1, "applications": apps}
        _atomic_write_json(self.path, payload)
        self._cache_key = None
        self._cache_apps = None
        if (os.environ.get("NM_CAREERS_BACKUP") or "1").strip() \
                not in ("0", "false", "no"):
            try:
                _atomic_write_json(self._backup_path(), payload)
            except OSError as exc:  # insurance, not the save itself
                _log.warning("career store backup failed: %s", exc)

    def _mutate(self, app: Application) -> Application:
        apps = self._load()
        apps[app.id] = app.to_dict()
        self._save(apps)
        return app

    def _require(self, app_id: str) -> Application:
        app = self.get(app_id)
        if app is None:
            raise CareerError(f"unknown application {app_id!r}")
        return app

    # ── CRUD ─────────────────────────────────────────────────────
    @_locked
    def add(
        self,
        company: str,
        role: str,
        *,
        source: str = "",
        link: str = "",
        stage: str = "saved",
        next_action: str = "",
        next_action_due: float | None = None,
        now: float | None = None,
    ) -> Application:
        """File a new application; its history opens at ``stage``."""
        company = (company or "").strip()
        role = (role or "").strip()
        if not company:
            raise CareerError("an application needs a company")
        if not role:
            raise CareerError("an application needs a role")
        if stage not in STAGES:
            raise CareerError(
                f"unknown stage {stage!r} (stages: {', '.join(STAGES)})")
        ts = time.time() if now is None else now
        app = Application(
            id="app_" + uuid.uuid4().hex[:12],
            company=company,
            role=role,
            stage=stage,
            source=(source or "").strip(),
            link=(link or "").strip(),
            history=[{"stage": stage, "at": ts, "note": "filed"}],
            next_action=(next_action or "").strip(),
            next_action_due=next_action_due,
            created_at=ts,
            updated_at=ts,
        )
        return self._mutate(app)

    @_locked
    def get(self, app_id: str) -> Application | None:
        raw = self._load().get(app_id or "")
        if not raw:
            return None
        try:
            return Application.from_dict(raw)
        except Exception:  # noqa: BLE001
            return None

    @_locked
    def list(self, *, include_closed: bool = True) -> list[Application]:
        """Every application, board order (filed order)."""
        out = []
        for raw in self._load().values():
            try:
                app = Application.from_dict(raw)
            except Exception:  # noqa: BLE001
                continue
            if app.closed and not include_closed:
                continue
            out.append(app)
        return sorted(out, key=lambda a: a.created_at)

    @_locked
    def remove(self, app_id: str) -> bool:
        apps = self._load()
        if app_id not in apps:
            return False
        del apps[app_id]
        self._save(apps)
        return True

    # ── pipeline movement ────────────────────────────────────────
    @_locked
    def move(
        self,
        app_id: str,
        stage: str,
        *,
        note: str = "",
        now: float | None = None,
    ) -> Application:
        """Move an application to ``stage``, appending to its history.

        An unknown stage is refused in words; a terminal application
        does not move (retrying a closed application is a new
        application).  Moving to the current stage is refused too —
        the history records real movement, not noise.
        """
        if stage not in STAGES:
            raise CareerError(
                f"unknown stage {stage!r} (stages: {', '.join(STAGES)})")
        app = self._require(app_id)
        if app.closed:
            raise CareerError(
                f"{app.company} — {app.role} is closed ({app.stage}); "
                "it can't move again — file a new application to retry")
        if stage == app.stage:
            raise CareerError(
                f"{app.company} — {app.role} is already at {stage}")
        ts = time.time() if now is None else now
        app.history.append(
            {"stage": stage, "at": ts, "note": (note or "").strip()})
        app.stage = stage
        app.updated_at = ts
        if app.closed:
            # A closed application has no next action.
            app.next_action = ""
            app.next_action_due = None
        return self._mutate(app)

    @_locked
    def set_next_action(
        self,
        app_id: str,
        text: str,
        due: float | None = None,
        *,
        now: float | None = None,
    ) -> Application:
        """Set (or clear, with empty text) the next action + due date."""
        app = self._require(app_id)
        if app.closed:
            raise CareerError(
                f"{app.company} — {app.role} is closed ({app.stage}); "
                "closed applications have no next action")
        app.next_action = (text or "").strip()
        app.next_action_due = due if app.next_action else None
        app.updated_at = time.time() if now is None else now
        return self._mutate(app)

    @_locked
    def add_note(
        self, app_id: str, text: str, *, now: float | None = None,
    ) -> Application:
        """Append a timestamped note (notes are append-only too)."""
        text = (text or "").strip()
        if not text:
            raise CareerError("a note needs text")
        app = self._require(app_id)
        ts = time.time() if now is None else now
        app.notes.append({"at": ts, "text": text})
        app.updated_at = ts
        return self._mutate(app)

    @_locked
    def attach_cv(
        self, app_id: str, artifact_id: str, *, now: float | None = None,
    ) -> Application:
        """Record which artifact (a CV / cover letter) went with this
        application.  The bytes live in the artifact store; the
        pipeline keeps the reference, so versions stay the artifact
        store's job and this store never copies documents."""
        app = self._require(app_id)
        app.cv_artifact_id = (artifact_id or "").strip()
        app.updated_at = time.time() if now is None else now
        return self._mutate(app)

    # ── derived views ────────────────────────────────────────────
    @_locked
    def funnel_counts(self) -> dict[str, int]:
        """Applications at each stage right now (all stages named)."""
        counts = {stage: 0 for stage in STAGES}
        for app in self.list():
            counts[app.stage] = counts.get(app.stage, 0) + 1
        return counts

    @_locked
    def submitted_since(self, since: float) -> int:
        """Applications filed at/after ``since`` that were actually
        submitted (their history reached ``applied`` or beyond)."""
        n = 0
        for app in self.list():
            if app.created_at >= since and app.reached("applied"):
                n += 1
        return n

    @_locked
    def by_company(self) -> dict[str, list[Application]]:
        """The per-employer records: applications grouped by company
        (normalised name), each with its full stage history — the
        careers class's memory shape beside the goal."""
        out: dict[str, list[Application]] = {}
        for app in self.list():
            out.setdefault(app.company.casefold(), []).append(app)
        return out

    @_locked
    def overdue_actions(self, *, now: float) -> list[Application]:
        """Active applications whose next action is past due."""
        out = []
        for app in self.list(include_closed=False):
            if (app.next_action_due is not None
                    and app.next_action_due < now):
                out.append(app)
        return out

    @_locked
    def due_soon_actions(
        self, *, now: float, within: float = 48 * 3600,
    ) -> list[Application]:
        """Active applications with a next action due within ``within``."""
        out = []
        for app in self.list(include_closed=False):
            if (app.next_action_due is not None
                    and now <= app.next_action_due <= now + within):
                out.append(app)
        return out

    @_locked
    def stale(self, *, now: float,
              days: int = STALE_DAYS) -> list[Application]:
        """Active applications sitting untouched: no next action
        scheduled (a future due date is a plan, not staleness) and
        no activity for ``days`` days."""
        cutoff = now - days * 86400
        out = []
        for app in self.list(include_closed=False):
            if app.next_action_due is not None:
                continue
            if app.updated_at < cutoff:
                out.append(app)
        return out

    # ── bulk + search + doctor (wave-12 surface) ─────────────────
    @_locked
    def add_many(self, rows: list[dict[str, Any]], *,
                 now: float | None = None) -> dict[str, Any]:
        """Bulk add in ONE load-modify-save transaction.

        Per-row error isolation: a bad row is named in ``errors``
        and never sinks the batch; good rows commit together.
        """
        apps = self._load()
        added: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        ts = time.time() if now is None else now
        for i, row in enumerate(rows or []):
            try:
                if not isinstance(row, dict):
                    raise CareerError("row must be a mapping")
                company = str(row.get("company") or "").strip()
                role = str(row.get("role") or "").strip()
                stage = str(row.get("stage") or "saved")
                if not company or not role:
                    raise CareerError("row needs company and role")
                if stage not in STAGES:
                    raise CareerError(f"unknown stage {stage!r}")
                # Round-trip fidelity: an exported row keeps its
                # id/history/notes/cv/timestamps on re-import (the
                # old bulk add silently reset all of them); a fresh
                # row mints an id and opens its history now.
                wanted_id = str(row.get("id") or "").strip()
                app_id = wanted_id if wanted_id and \
                    wanted_id not in apps else \
                    "app_" + uuid.uuid4().hex[:12]
                while app_id in apps:
                    app_id = "app_" + uuid.uuid4().hex[:12]
                history = [dict(h) for h in row.get("history") or []
                           if isinstance(h, dict)
                           and h.get("stage") in STAGES]
                if not history:
                    history = [{"stage": stage, "at": ts,
                                "note": "filed (bulk)"}]
                elif history[-1].get("stage") in STAGES:
                    stage = str(history[-1]["stage"])
                created = _as_float_or_none(row.get("created_at")) or ts
                app = Application(
                    id=app_id, company=company, role=role, stage=stage,
                    source=str(row.get("source") or "").strip(),
                    link=str(row.get("link") or "").strip(),
                    history=history,
                    notes=[dict(n) for n in row.get("notes") or []
                           if isinstance(n, dict)],
                    next_action=str(row.get("next_action") or "").strip(),
                    next_action_due=_as_float_or_none(
                        row.get("next_action_due")),
                    cv_artifact_id=str(
                        row.get("cv_artifact_id") or "").strip(),
                    created_at=created,
                    updated_at=_as_float_or_none(
                        row.get("updated_at")) or ts)
                apps[app.id] = app.to_dict()
                added.append(app.to_dict())
            except Exception as exc:  # noqa: BLE001 — isolate per row
                errors.append({"index": i,
                               "error": f"{type(exc).__name__}: {exc}"})
        if added:
            self._save(apps)
        return {"ok": not errors, "added": added, "errors": errors,
                "total": len(rows or [])}

    @_locked
    def move_many(self, moves: list[dict[str, Any]], *,
                  now: float | None = None) -> dict[str, Any]:
        """Bulk stage moves, one transaction, per-move isolation.
        Each move: ``{id|app_id, stage, note?}``.  Same refusals as
        :meth:`move` (closed / same-stage / unknown), named per row."""
        apps = self._load()
        moved: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        ts = time.time() if now is None else now
        for i, row in enumerate(moves or []):
            try:
                if not isinstance(row, dict):
                    raise CareerError("move must be a mapping")
                app_id = str(row.get("id") or row.get("app_id") or "")
                stage = str(row.get("stage") or "")
                if stage not in STAGES:
                    raise CareerError(f"unknown stage {stage!r}")
                raw = apps.get(app_id)
                if not raw:
                    raise CareerError(f"unknown application {app_id!r}")
                app = Application.from_dict(raw)
                if app.closed:
                    raise CareerError(
                        f"{app.company} — {app.role} is closed "
                        f"({app.stage})")
                if stage == app.stage:
                    raise CareerError(f"already at {stage}")
                app.history.append({
                    "stage": stage, "at": ts,
                    "note": str(row.get("note") or "").strip()})
                app.stage = stage
                app.updated_at = ts
                if app.closed:
                    app.next_action = ""
                    app.next_action_due = None
                apps[app.id] = app.to_dict()
                moved.append(app.to_dict())
            except Exception as exc:  # noqa: BLE001 — isolate per row
                errors.append({"index": i,
                               "error": f"{type(exc).__name__}: {exc}"})
        if moved:
            self._save(apps)
        return {"ok": not errors, "moved": moved, "errors": errors,
                "total": len(moves or [])}

    @_locked
    def search(self, query: str = "", *, stage: str = "",
               source: str = "",
               include_closed: bool = True) -> list[Application]:
        """Filter by free text (company/role/notes/next action),
        stage and/or source.  Empty query = everything matching."""
        needle = (query or "").casefold()
        out = []
        for app in self.list(include_closed=include_closed):
            if stage and app.stage != stage:
                continue
            if source and app.source.casefold() != source.casefold():
                continue
            if needle:
                hay = " ".join([
                    app.company, app.role, app.source, app.next_action,
                    " ".join(str(n.get("text", ""))
                             for n in app.notes)]).casefold()
                if needle not in hay:
                    continue
            out.append(app)
        return out

    @_locked
    def find_duplicates(self) -> list[dict[str, Any]]:
        """Same company+role filed more than once (case-insensitive),
        named with ids/stages so the owner decides — never auto-merged."""
        groups: dict[tuple[str, str], list[Application]] = {}
        for app in self.list():
            key = (app.company.casefold(), app.role.casefold())
            groups.setdefault(key, []).append(app)
        return [{"company": apps[0].company, "role": apps[0].role,
                 "count": len(apps),
                 "applications": [{"id": a.id, "stage": a.stage}
                                  for a in apps]}
                for apps in groups.values() if len(apps) > 1]

    @_locked
    def doctor(self) -> dict[str, Any]:
        """Store health: counts, backup, recovery, duplicates."""
        apps = self.list()
        return {
            "ok": self._unreadable is None,
            "path": str(self.path),
            "applications": len(apps),
            "funnel": self.funnel_counts(),
            "backup_exists": self._backup_path().exists(),
            "recovered_from_backup": self.recovered_from_backup,
            "unreadable": (str(self._unreadable)
                           if self._unreadable else None),
            "duplicates": self.find_duplicates(),
        }

    @_locked
    def merge_duplicates(self, keep_id: str,
                         merge_id: str) -> dict[str, Any]:
        """Merge a duplicate application into the keeper.

        Histories interleave by timestamp (append-only facts from
        both), notes union, the furthest stage wins, next action /
        CV fill from whichever has them.  The merged row is removed
        only after its facts live on the keeper, and a note records
        the merge — never a silent auto-merge: the owner names both.
        """
        if keep_id == merge_id:
            raise CareerError("cannot merge an application into itself")
        apps = self._load()
        keep = self._require(keep_id)
        other = self._require(merge_id)
        history = sorted(
            [dict(h) for h in keep.history + other.history],
            key=lambda h: float(h.get("at") or 0.0))
        # Collapse consecutive same-stage entries (both filed at
        # saved) so stage_since/durations stay truthful.
        collapsed: list[dict[str, Any]] = []
        for entry in history:
            if collapsed and collapsed[-1].get("stage") == \
                    entry.get("stage"):
                continue
            collapsed.append(entry)
        notes = list(keep.notes)
        seen = {(n.get("at"), n.get("text")) for n in notes}
        for note in other.notes:
            if (note.get("at"), note.get("text")) not in seen:
                notes.append(dict(note))
        notes.sort(key=lambda n: float(n.get("at") or 0.0))
        # Furthest funnel stage wins (a duplicate filed later at
        # "applied" must not regress an interview); a terminal
        # keeper stays terminal.  If the winning stage is not the
        # last history entry, append a merge entry so history and
        # stage agree (from_dict trusts history).
        def _rank(app: Application) -> int:
            return FUNNEL_STAGES.index(app.stage) \
                if app.stage in FUNNEL_STAGES else -1

        if keep.closed:
            winning = keep.stage
        elif other.closed:
            winning = keep.stage
        else:
            winning = keep.stage if _rank(keep) >= _rank(other) \
                else other.stage
        if collapsed and collapsed[-1].get("stage") != winning:
            collapsed.append({"stage": winning, "at": time.time(),
                              "note": "merge: furthest stage kept"})
        merged = Application(
            id=keep.id, company=keep.company, role=keep.role,
            stage=winning,
            source=keep.source or other.source,
            link=keep.link or other.link,
            history=collapsed, notes=notes,
            next_action=keep.next_action or other.next_action,
            next_action_due=(keep.next_action_due
                             if keep.next_action_due is not None
                             else other.next_action_due),
            cv_artifact_id=keep.cv_artifact_id or other.cv_artifact_id,
            created_at=min(keep.created_at, other.created_at),
            updated_at=time.time())
        merged.notes.append({
            "at": merged.updated_at,
            "text": f"merged duplicate {merge_id} "
                    f"({other.company} — {other.role})"})
        apps[keep.id] = merged.to_dict()
        del apps[merge_id]
        self._save(apps)
        return {"ok": True, "kept": merged.to_dict(),
                "merged_id": merge_id}

    @_locked
    def reopen(self, app_id: str, *, stage: str = "applied",
               note: str = "", now: float | None = None) -> Application:
        """Reopen a closed application as a NEW application.

        The closed record stays closed (its outcome is a fact);
        the retry is a fresh row linked by note to its predecessor,
        inheriting company/role/source/link/CV.  Owner override of
        the terminal rule without rewriting history.
        """
        if stage not in ACTIVE_STAGES:
            raise CareerError(
                f"reopen stage must be active ({', '.join(ACTIVE_STAGES)})")
        old = self._require(app_id)
        if not old.closed:
            raise CareerError(
                f"{old.company} — {old.role} is not closed "
                f"({old.stage}); move it instead")
        ts = time.time() if now is None else now
        app = Application(
            id="app_" + uuid.uuid4().hex[:12],
            company=old.company, role=old.role, stage=stage,
            source=old.source, link=old.link,
            history=[{"stage": stage, "at": ts,
                      "note": (note or f"reopened from {old.id} "
                                       f"(was {old.stage})").strip()}],
            notes=[{"at": ts,
                    "text": f"retry of {old.id} (closed {old.stage})"}],
            cv_artifact_id=old.cv_artifact_id,
            created_at=ts, updated_at=ts)
        return self._mutate(app)
