"""The recruitment store — per-vacancy jobs, durable.

The recruiter's side of hiring, the complement of the owner's own
career pipeline (:mod:`nomorals.careers`): where careers tracks the
applications *the owner* files, this store tracks the vacancies
*Devon recruits for* — each vacancy an independent job with its own
candidate queue, its own scraper state, its own stats and its own
CV flow.  A candidate belongs to exactly one vacancy; queues never
mix, and a vacancy's stats are computed from its own queue only.

Persistence follows the careers store — the repo's shape model for
a personal tracker: one JSON file, read through the storeguard
family guard (unreadable bytes are quarantined and saves then
refuse rather than overwriting them), written atomically via a
tmp file + replace.  The store lives at
``<home>/recruitment/vacancies.json`` (see :func:`recruitment_path`,
the ``finance_paths`` pattern).

Candidate history is append-only: intake and every tiering are
facts with timestamps, never rewritten — the /status board and any
later audit read what actually happened to a candidate, not a
recomputed present.

God-tier hardening (the store department of the recruitment
corporation):

* **Pipeline** — candidates move through named stages (intake →
  screening → shortlisted → interview → offer → hired, plus
  rejected/withdrawn) with notes, assignee and stage-age tracking.
  The owner can move anyone anywhere, including back from a
  terminal stage: stages are visibility, never artificial gates.
* **Speed** — signature-cached reads (no re-parse per call), one
  load + one save per batch intake (dedupe via key index, tiering
  scored in parallel lanes), one-pass stats/funnel for every
  vacancy instead of a reload per vacancy.  Concurrent intakes in
  different groups serialise on a thread + cross-process file lock
  around the read-modify-write, never losing each other.
* **Recovery / audit / learning** — last-good ``.bak`` kept on
  every save and restored after corruption (quarantined bytes
  preserved), a persisted audit ledger, and success AND failure
  outcomes recorded into department learning.
"""

from __future__ import annotations

import contextlib
import copy
import json
import os
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator, Sequence

try:  # POSIX advisory locking; absent elsewhere -> thread lock only
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]

from ..core.logging_setup import get_logger
from ..core.storeguard import StoreUnreadableError, read_json_file
from .learning import record_outcome, recorded
from .tiering import tier_candidate

_log = get_logger("nomorals.recruitment")

__all__ = [
    "Candidate",
    "PIPELINE_STAGES",
    "RecruitmentError",
    "RecruitmentStore",
    "SCRAPE_RESULTS",
    "Vacancy",
    "VACANCY_STATUSES",
    "recruitment_path",
]

#: A vacancy is live, paused (keeps its queue, takes no new
#: candidates), or closed (finished — never takes candidates again).
VACANCY_STATUSES: tuple[str, ...] = ("open", "paused", "closed")

#: Scrape outcomes recorded on the vacancy.
SCRAPE_RESULTS: tuple[str, ...] = ("never", "ok", "failed")

#: Candidate pipeline stages, in funnel order.  Terminal stages are
#: hired/rejected/withdrawn — terminal for reporting, never a lock:
#: the owner may move a candidate back at any time.
PIPELINE_STAGES: tuple[str, ...] = (
    "intake", "screening", "shortlisted", "interview", "offer",
    "hired", "rejected", "withdrawn",
)
TERMINAL_STAGES: frozenset[str] = frozenset(
    {"hired", "rejected", "withdrawn"})


class RecruitmentError(ValueError):
    """A recruitment operation refused in words (unknown vacancy,
    closed vacancy, duplicate intake, bad status).  A ValueError so
    surfaces handle it like the careers store's input errors."""


def recruitment_path(settings: Any = None) -> Path:
    """The recruitment store path, honoring the runtime settings home.

    Mirrors :func:`nomorals.careers.store.careers_path`: the settings
    home when one is in force, else ``~/.nomorals``.
    """
    if settings is not None:
        home = getattr(settings, "home_path", None)
        if home is not None:
            return Path(home) / "recruitment" / "vacancies.json"
    return Path.home() / ".nomorals" / "recruitment" / "vacancies.json"


def _clean_str(value: Any) -> str:
    return str(value or "").strip()


def _clean_skills(value: Any) -> list[str]:
    if isinstance(value, str):
        parts = value.split(",")
    elif isinstance(value, (list, tuple)):
        parts = [str(v) for v in value]
    else:
        return []
    return [p.strip() for p in parts if p.strip()]


def _dedupe_key(email: str, phone: str, cv_url: str,
                name: str) -> str:
    """What makes two intakes the same candidate in one vacancy:
    the email first, then the phone, then the CV link, then the
    name — each casefolded / digit-stripped so a re-scrape that
    re-spells the same person does not queue them twice."""
    if email:
        return "email:" + email.strip().casefold()
    digits = "".join(c for c in phone if c.isdigit())
    if digits:
        return "phone:" + digits
    if cv_url:
        return "cv:" + cv_url.strip().casefold()
    if name:
        return "name:" + name.strip().casefold()
    return ""


@dataclass
class Vacancy:
    """One vacancy Devon recruits for — an independent job."""

    id: str
    title: str
    employer: str
    deadline: float | None = None
    source_url: str = ""
    source_kind: str = "auto"      # auto | json | html
    required_skills: list[str] = field(default_factory=list)
    min_years: float = 0.0
    location: str = ""
    status: str = "open"
    created_at: float = 0.0
    updated_at: float = 0.0
    last_scrape_at: float | None = None
    last_scrape_result: str = "never"
    last_scrape_error: str = ""
    scraped_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable dict."""
        return {
            "id": self.id,
            "title": self.title,
            "employer": self.employer,
            "deadline": self.deadline,
            "source_url": self.source_url,
            "source_kind": self.source_kind,
            "required_skills": list(self.required_skills),
            "min_years": self.min_years,
            "location": self.location,
            "status": self.status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "last_scrape_at": self.last_scrape_at,
            "last_scrape_result": self.last_scrape_result,
            "last_scrape_error": self.last_scrape_error,
            "scraped_count": self.scraped_count,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Vacancy:
        """Build from a stored dict, normalising unknown values."""
        status = str(data.get("status", "open") or "open")
        if status not in VACANCY_STATUSES:
            status = "open"
        kind = str(data.get("source_kind", "auto") or "auto")
        if kind not in ("auto", "json", "html"):
            kind = "auto"
        result = str(data.get("last_scrape_result", "never") or "never")
        if result not in SCRAPE_RESULTS:
            result = "never"
        return cls(
            id=str(data.get("id", "")),
            title=str(data.get("title", "")),
            employer=str(data.get("employer", "")),
            deadline=(float(data["deadline"])
                      if data.get("deadline") else None),
            source_url=_clean_str(data.get("source_url")),
            source_kind=kind,
            required_skills=_clean_skills(data.get("required_skills")),
            min_years=float(data.get("min_years", 0) or 0),
            location=_clean_str(data.get("location")),
            status=status,
            created_at=float(data.get("created_at", 0) or 0),
            updated_at=float(data.get("updated_at", 0) or 0),
            last_scrape_at=(float(data["last_scrape_at"])
                            if data.get("last_scrape_at") else None),
            last_scrape_result=result,
            last_scrape_error=_clean_str(data.get("last_scrape_error")),
            scraped_count=int(data.get("scraped_count", 0) or 0),
        )


@dataclass
class Candidate:
    """One candidate in one vacancy's queue, at one pipeline stage."""

    id: str
    vacancy_id: str
    name: str
    email: str = ""
    phone: str = ""
    location: str = ""
    years: float = 0.0
    skills: list[str] = field(default_factory=list)
    cv_text: str = ""
    cv_artifact_id: str = ""
    cv_url: str = ""
    source: str = "manual"        # manual | scrape | tool | import
    score: float = 0.0
    tier: str = ""
    tier_reasons: list[str] = field(default_factory=list)
    stage: str = "intake"
    stage_updated_at: float = 0.0
    assignee: str = ""
    history: list[dict[str, Any]] = field(default_factory=list)
    created_at: float = 0.0
    updated_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable dict."""
        return {
            "id": self.id,
            "vacancy_id": self.vacancy_id,
            "name": self.name,
            "email": self.email,
            "phone": self.phone,
            "location": self.location,
            "years": self.years,
            "skills": list(self.skills),
            "cv_text": self.cv_text,
            "cv_artifact_id": self.cv_artifact_id,
            "cv_url": self.cv_url,
            "source": self.source,
            "score": self.score,
            "tier": self.tier,
            "tier_reasons": list(self.tier_reasons),
            "stage": self.stage,
            "stage_updated_at": self.stage_updated_at,
            "assignee": self.assignee,
            "history": list(self.history),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Candidate:
        """Build from a stored dict; pre-pipeline rows land in intake."""
        stage = str(data.get("stage", "intake") or "intake")
        if stage not in PIPELINE_STAGES:
            stage = "intake"
        created = float(data.get("created_at", 0) or 0)
        return cls(
            id=str(data.get("id", "")),
            vacancy_id=str(data.get("vacancy_id", "")),
            name=str(data.get("name", "")),
            email=_clean_str(data.get("email")),
            phone=_clean_str(data.get("phone")),
            location=_clean_str(data.get("location")),
            years=float(data.get("years", 0) or 0),
            skills=_clean_skills(data.get("skills")),
            cv_text=str(data.get("cv_text", "") or ""),
            cv_artifact_id=_clean_str(data.get("cv_artifact_id")),
            cv_url=_clean_str(data.get("cv_url")),
            source=str(data.get("source", "manual") or "manual"),
            score=float(data.get("score", 0) or 0),
            tier=str(data.get("tier", "") or ""),
            tier_reasons=[str(r) for r in data.get("tier_reasons") or []],
            stage=stage,
            stage_updated_at=float(
                data.get("stage_updated_at", 0) or created),
            assignee=_clean_str(data.get("assignee")),
            history=[dict(h) for h in data.get("history") or []
                     if isinstance(h, dict)],
            created_at=created,
            updated_at=float(data.get("updated_at", 0) or 0),
        )


def _empty() -> dict[str, Any]:
    return {"vacancies": {}, "candidates": {}, "audit": []}


class RecruitmentStore:
    """Persistent vacancy registry.  JSON file, careers-shape.

    Thread-safe and multi-instance safe; reads are signature-cached,
    writes are one atomic save per operation or batch.
    """

    def __init__(self, path: str | Path | None = None) -> None:
        if path is None:
            path = recruitment_path()
        self.path = Path(path)
        #: Set when the last _load found the file unreadable; while
        #: set, _save refuses rather than overwriting the quarantined
        #: bytes (data-loss family guard, the careers precedent).
        self._unreadable: BaseException | None = None
        self._lock = threading.RLock()
        self._file_lock_depth = 0
        self._cache: dict[str, Any] | None = None
        self._signature: tuple[int, int, int] | None = None
        self.version = 0
        self.recovered_from_backup = False

    # ── persistence ──────────────────────────────────────────────
    def _stat_signature(self) -> tuple[int, int, int] | None:
        try:
            st = self.path.stat()
        except OSError:
            return None
        return (st.st_ino, st.st_mtime_ns, st.st_size)

    def _load(self) -> dict[str, Any]:
        """Current data (cached by file signature; treat as read-only
        outside a write transaction — mutations deepcopy first)."""
        signature = self._stat_signature()
        if self._cache is not None and signature == self._signature:
            return self._cache
        data, exc = read_json_file(
            self.path, site="recruitment.store._load", logger=_log)
        if exc is not None:
            # Corruption recovery: quarantined bytes stay preserved;
            # a parseable last-good backup becomes the live data.
            backup = self.path.with_suffix(".json.bak")
            recovered = None
            try:
                raw = json.loads(backup.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    recovered = raw
            except (OSError, ValueError):
                recovered = None
            if recovered is not None:
                self._unreadable = None
                self.recovered_from_backup = True
                record_outcome("recover", True,
                               detail="restored recruitment from .bak")
                data = recovered
            else:
                self._unreadable = exc
                self._cache = _empty()
                self._signature = signature
                return self._cache
        if data is not None:
            self._unreadable = None
            vacancies = data.get("vacancies")
            candidates = data.get("candidates")
            audit = data.get("audit")
            self._cache = {
                "vacancies": vacancies if isinstance(vacancies, dict)
                             else {},
                "candidates": candidates if isinstance(candidates, dict)
                              else {},
                "audit": audit if isinstance(audit, list) else [],
            }
        else:
            self._cache = _empty()
        self._signature = self._stat_signature()
        return self._cache

    def _save(self, data: dict[str, Any]) -> None:
        unreadable = getattr(self, "_unreadable", None)
        if unreadable is not None:
            raise StoreUnreadableError(
                f"recruitment store {self.path} is unreadable "
                f"({unreadable}); original bytes quarantined to "
                f"{self.path.name}.corrupt — refusing to overwrite them")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent),
                                   prefix=".recruit-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump({"version": 1, **data}, handle, indent=1)
                handle.flush()
                os.fsync(handle.fileno())
            if self.path.exists():
                with contextlib.suppress(OSError):
                    backup_tmp = self.path.with_suffix(".json.bak.tmp")
                    backup_tmp.write_bytes(self.path.read_bytes())
                    os.replace(backup_tmp,
                               self.path.with_suffix(".json.bak"))
            os.replace(tmp, self.path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        self._cache = data
        self._signature = self._stat_signature()
        self.version += 1

    @contextlib.contextmanager
    def _file_lock(self) -> Iterator[None]:
        """Cross-process advisory lock (re-entrant per instance)."""
        if fcntl is None or self._file_lock_depth:
            self._file_lock_depth += 1
            try:
                yield
            finally:
                self._file_lock_depth -= 1
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self.path.with_suffix(".lock"), "a+")
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            self._file_lock_depth += 1
            try:
                yield
            finally:
                self._file_lock_depth -= 1
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()

    @contextlib.contextmanager
    def _write_txn(self) -> Iterator[dict[str, Any]]:
        """Serialized read-modify-write yielding a mutable deepcopy.

        The caller mutates and the transaction saves exactly once;
        an exception saves nothing (atomicity + rollback).
        """
        with self._lock, self._file_lock():
            self._signature = None  # force fresh read under the lock
            data = copy.deepcopy(self._load())
            yield data
            self._save(data)

    @staticmethod
    def _audit(data: dict[str, Any], event: str, subject: str = "",
               detail: str = "") -> None:
        data.setdefault("audit", []).append({
            "event": event, "subject": subject,
            "detail": detail, "at": time.time()})
        # Owner cap: NM_RECRUITMENT_AUDIT_MAX, 0 = unlimited.
        try:
            cap = int(os.environ.get("NM_RECRUITMENT_AUDIT_MAX", "1000"))
        except ValueError:
            cap = 1000
        if cap > 0:
            data["audit"] = data["audit"][-cap:]

    def audit(self, limit: int = 50) -> list[dict[str, Any]]:
        """Recent audit events, oldest first."""
        with self._lock:
            events = [dict(e) for e in self._load().get("audit", [])
                      if isinstance(e, dict)]
        return events[-max(1, int(limit)):]

    def _require_vacancy(self, vacancy_id: str,
                         data: dict[str, Any] | None = None) -> Vacancy:
        raw = (data or self._load())["vacancies"].get(vacancy_id or "")
        if not raw:
            raise RecruitmentError(f"unknown vacancy {vacancy_id!r}")
        return Vacancy.from_dict(raw)

    # ── vacancies ────────────────────────────────────────────────
    def add_vacancy(
        self,
        title: str,
        employer: str,
        *,
        deadline: float | None = None,
        source_url: str = "",
        source_kind: str = "auto",
        required_skills: Any = None,
        min_years: float = 0.0,
        location: str = "",
        now: float | None = None,
    ) -> Vacancy:
        """Open a vacancy — its own job, its own queue from birth."""
        with recorded("add_vacancy", detail=str(title)[:80]):
            title = _clean_str(title)
            employer = _clean_str(employer)
            if not title:
                raise RecruitmentError("a vacancy needs a title")
            if not employer:
                raise RecruitmentError("a vacancy needs an employer")
            kind = _clean_str(source_kind).lower() or "auto"
            if kind not in ("auto", "json", "html"):
                raise RecruitmentError(
                    f"unknown source kind {kind!r} (auto | json | html)")
            ts = time.time() if now is None else now
            vac = Vacancy(
                id="vac_" + uuid.uuid4().hex[:12],
                title=title,
                employer=employer,
                deadline=deadline,
                source_url=_clean_str(source_url),
                source_kind=kind,
                required_skills=_clean_skills(required_skills),
                min_years=float(min_years or 0),
                location=_clean_str(location),
                status="open",
                created_at=ts,
                updated_at=ts,
            )
            with self._write_txn() as data:
                data["vacancies"][vac.id] = vac.to_dict()
                self._audit(data, "add_vacancy", vac.id,
                            f"{employer} — {title}")
            return vac

    def get_vacancy(self, vacancy_id: str) -> Vacancy | None:
        with self._lock:
            raw = self._load()["vacancies"].get(vacancy_id or "")
        if not raw:
            return None
        try:
            return Vacancy.from_dict(raw)
        except Exception:  # noqa: BLE001
            return None

    def list_vacancies(self) -> list[Vacancy]:
        """Every vacancy, opened order."""
        with self._lock:
            raws = list(self._load()["vacancies"].values())
        out = []
        for raw in raws:
            try:
                out.append(Vacancy.from_dict(raw))
            except Exception:  # noqa: BLE001
                continue
        return sorted(out, key=lambda v: v.created_at)

    def remove_vacancy(self, vacancy_id: str) -> bool:
        with recorded("remove_vacancy", detail=str(vacancy_id)) as outcome:
            with self._write_txn() as data:
                if vacancy_id not in data["vacancies"]:
                    outcome["success"] = False
                    return False
                del data["vacancies"][vacancy_id]
                for cid in [c for c, raw in data["candidates"].items()
                            if isinstance(raw, dict)
                            and raw.get("vacancy_id") == vacancy_id]:
                    del data["candidates"][cid]
                self._audit(data, "remove_vacancy", vacancy_id)
            return True

    def set_vacancy_status(
        self, vacancy_id: str, status: str, *,
        now: float | None = None,
    ) -> Vacancy:
        if status not in VACANCY_STATUSES:
            raise RecruitmentError(
                f"unknown status {status!r} "
                f"(statuses: {', '.join(VACANCY_STATUSES)})")
        with recorded("set_vacancy_status", detail=status):
            with self._write_txn() as data:
                vac = self._require_vacancy(vacancy_id, data)
                vac.status = status
                vac.updated_at = time.time() if now is None else now
                data["vacancies"][vac.id] = vac.to_dict()
                self._audit(data, "set_vacancy_status", vac.id, status)
            return vac

    def set_source(
        self, vacancy_id: str, source_url: str, *,
        source_kind: str = "auto",
        now: float | None = None,
    ) -> Vacancy:
        """Point a vacancy at its applicant source (URL + kind)."""
        with self._write_txn() as data:
            vac = self._require_vacancy(vacancy_id, data)
            kind = _clean_str(source_kind).lower() or "auto"
            if kind not in ("auto", "json", "html"):
                raise RecruitmentError(
                    f"unknown source kind {kind!r} (auto | json | html)")
            vac.source_url = _clean_str(source_url)
            vac.source_kind = kind
            vac.updated_at = time.time() if now is None else now
            data["vacancies"][vac.id] = vac.to_dict()
            self._audit(data, "set_source", vac.id, vac.source_url)
        return vac

    def update_vacancy(self, vacancy_id: str, *,
                       retier: bool = False,
                       now: float | None = None,
                       **fields: Any) -> Vacancy:
        """Update vacancy fields; optionally re-tier its whole queue.

        Accepts title/employer/deadline/source_url/source_kind/
        required_skills/min_years/location.  ``retier=True`` scores
        the queue against the new requirements in parallel lanes and
        persists once — requirements changing never leaves stale
        tiers behind.
        """
        allowed = {"title", "employer", "deadline", "source_url",
                   "source_kind", "required_skills", "min_years",
                   "location"}
        unknown = set(fields) - allowed
        if unknown:
            raise RecruitmentError(
                f"unknown vacancy fields {sorted(unknown)}")
        with recorded("update_vacancy", detail=vacancy_id):
            with self._write_txn() as data:
                vac = self._require_vacancy(vacancy_id, data)
                for key, value in fields.items():
                    if key == "required_skills":
                        value = _clean_skills(value)
                    elif key in ("title", "employer", "source_url",
                                 "location"):
                        value = _clean_str(value)
                        if key in ("title", "employer") and not value:
                            raise RecruitmentError(
                                f"a vacancy needs a {key}")
                    elif key == "source_kind":
                        value = _clean_str(value).lower() or "auto"
                        if value not in ("auto", "json", "html"):
                            raise RecruitmentError(
                                f"unknown source kind {value!r}")
                    elif key == "min_years":
                        value = float(value or 0)
                    setattr(vac, key, value)
                vac.updated_at = time.time() if now is None else now
                data["vacancies"][vac.id] = vac.to_dict()
                self._audit(data, "update_vacancy", vac.id,
                            ",".join(sorted(fields)))
                if retier:
                    self._retier_in(data, vac, now=now)
            return vac

    def record_scrape(
        self, vacancy_id: str, result: str, *, error: str = "",
        new_count: int = 0, now: float | None = None,
    ) -> Vacancy:
        """Stamp a vacancy's scrape state — per vacancy, never global."""
        if result not in ("ok", "failed"):
            raise RecruitmentError(
                f"unknown scrape result {result!r} (ok | failed)")
        with self._write_txn() as data:
            vac = self._require_vacancy(vacancy_id, data)
            ts = time.time() if now is None else now
            vac.last_scrape_at = ts
            vac.last_scrape_result = result
            vac.last_scrape_error = _clean_str(error)
            if result == "ok":
                vac.scraped_count += int(new_count or 0)
            vac.updated_at = ts
            data["vacancies"][vac.id] = vac.to_dict()
            self._audit(data, "record_scrape", vac.id,
                        f"{result} new={new_count} {error}".strip())
        return vac

    # ── candidates ───────────────────────────────────────────────
    def _build_candidate(self, vacancy_id: str, item: dict[str, Any],
                         *, source: str, ts: float) -> Candidate:
        name = _clean_str(item.get("name"))
        if not name:
            raise RecruitmentError("a candidate needs a name")
        return Candidate(
            id="cand_" + uuid.uuid4().hex[:12],
            vacancy_id=vacancy_id,
            name=name,
            email=_clean_str(item.get("email")),
            phone=_clean_str(item.get("phone")),
            location=_clean_str(item.get("location")),
            years=float(item.get("years", 0) or 0),
            skills=_clean_skills(item.get("skills")),
            cv_text=str(item.get("cv_text", "") or ""),
            cv_artifact_id=_clean_str(item.get("cv_artifact_id")),
            cv_url=_clean_str(item.get("cv_url")),
            source=_clean_str(item.get("source")) or source,
            stage="intake",
            stage_updated_at=ts,
            history=[{"event": "intake", "at": ts,
                      "note": _clean_str(item.get("source")) or source}],
            created_at=ts,
            updated_at=ts,
        )

    @staticmethod
    def _tier_into(cand: Candidate, vac: Vacancy, ts: float) -> None:
        result = tier_candidate(cand, vac)
        cand.score = result.score
        cand.tier = result.tier
        cand.tier_reasons = list(result.reasons)
        cand.history.append({"event": "tiered", "at": ts,
                             "tier": result.tier,
                             "score": result.score})

    def add_candidates(
        self, vacancy_id: str, items: Sequence[dict[str, Any]], *,
        source: str = "manual", now: float | None = None,
    ) -> dict[str, Any]:
        """Batch intake: one load, dedupe index, parallel tiering,
        one save — however many candidates the batch carries.

        Returns ``{"new": [Candidate], "duplicates": [Candidate],
        "errors": [{"index", "error"}]}``.  A bad row is named and
        skipped; the rest land (failure isolation).  A closed or
        paused vacancy refuses the whole batch in words.
        """
        ts = time.time() if now is None else now
        items = list(items)
        with recorded("add_candidates",
                      detail=f"vacancy={vacancy_id} batch={len(items)}") \
                as outcome:
            with self._write_txn() as data:
                vac = self._require_vacancy(vacancy_id, data)
                if vac.status != "open":
                    raise RecruitmentError(
                        f"{vac.employer} — {vac.title} is {vac.status}; "
                        "it takes no new candidates")
                # Dedupe index over this vacancy's queue: O(queue)
                # once, O(1) per intake — never a scan per candidate.
                index: dict[str, Candidate] = {}
                for raw in data["candidates"].values():
                    if not isinstance(raw, dict):
                        continue
                    if raw.get("vacancy_id") != vacancy_id:
                        continue
                    other = Candidate.from_dict(raw)
                    key = _dedupe_key(other.email, other.phone,
                                      other.cv_url, other.name)
                    if key:
                        index.setdefault(key, other)
                new: list[Candidate] = []
                duplicates: list[Candidate] = []
                errors: list[dict[str, Any]] = []
                for position, item in enumerate(items):
                    try:
                        cand = self._build_candidate(
                            vacancy_id, dict(item), source=source, ts=ts)
                    except (RecruitmentError, TypeError, ValueError) as exc:
                        errors.append({"index": position,
                                       "error": str(exc)})
                        continue
                    key = _dedupe_key(cand.email, cand.phone,
                                      cand.cv_url, cand.name)
                    if key and key in index:
                        duplicates.append(index[key])
                        continue
                    if key:
                        index[key] = cand
                    new.append(cand)
                # Tiering stage: pure scoring, parallel lanes on big
                # batches (per-candidate key), order preserved.
                if len(new) >= 32:
                    try:
                        from ..core.lanes import (
                            PriorityLaneExecutor, STANDARD)
                        from .operations import workers

                        def _score(cand: Candidate) -> Any:
                            return tier_candidate(cand, vac)

                        with PriorityLaneExecutor(
                                workers=workers(),
                                thread_name_prefix="nm-recruit-tier", work_kind="unknown") as lanes:
                            futures = [lanes.submit(
                                _score, cand, priority=STANDARD,
                                key=f"recruit-tier-{cand.id}")
                                for cand in new]
                            results = [f.result() for f in futures]
                        for cand, result in zip(new, results):
                            cand.score = result.score
                            cand.tier = result.tier
                            cand.tier_reasons = list(result.reasons)
                            cand.history.append({
                                "event": "tiered", "at": ts,
                                "tier": result.tier,
                                "score": result.score})
                    except Exception:  # noqa: BLE001 - inline fallback
                        for cand in new:
                            if not cand.tier:
                                self._tier_into(cand, vac, ts)
                else:
                    for cand in new:
                        self._tier_into(cand, vac, ts)
                for cand in new:
                    data["candidates"][cand.id] = cand.to_dict()
                self._audit(data, "add_candidates", vacancy_id,
                            f"new={len(new)} dup={len(duplicates)} "
                            f"errors={len(errors)}")
            outcome["success"] = not errors
            outcome["detail"] = (f"new={len(new)} dup={len(duplicates)} "
                                 f"errors={len(errors)}")
            return {"new": new, "duplicates": duplicates,
                    "errors": errors}

    def add_candidate(
        self,
        vacancy_id: str,
        *,
        name: str,
        email: str = "",
        phone: str = "",
        location: str = "",
        years: float = 0.0,
        skills: Any = None,
        cv_text: str = "",
        cv_artifact_id: str = "",
        cv_url: str = "",
        source: str = "manual",
        now: float | None = None,
    ) -> tuple[Candidate, bool]:
        """Intake one candidate into one vacancy's queue.

        Runs the tiering rules at intake and records the tier + its
        reasons on the candidate, with intake/tiered history.  A
        duplicate (same contact/CV in this vacancy) returns the
        existing candidate with ``is_new=False`` — the queue never
        holds the same person twice.  A closed or paused vacancy
        refuses the intake in words.
        """
        result = self.add_candidates(
            vacancy_id,
            [{"name": name, "email": email, "phone": phone,
              "location": location, "years": years, "skills": skills,
              "cv_text": cv_text, "cv_artifact_id": cv_artifact_id,
              "cv_url": cv_url, "source": source}],
            source=source, now=now)
        if result["errors"]:
            raise RecruitmentError(result["errors"][0]["error"])
        if result["new"]:
            return result["new"][0], True
        return result["duplicates"][0], False

    def get_candidate(self, candidate_id: str) -> Candidate | None:
        with self._lock:
            raw = self._load()["candidates"].get(candidate_id or "")
        if not raw:
            return None
        try:
            return Candidate.from_dict(raw)
        except Exception:  # noqa: BLE001
            return None

    def list_candidates(self, vacancy_id: str) -> list[Candidate]:
        """One vacancy's queue, intake order — never another's."""
        with self._lock:
            raws = list(self._load()["candidates"].values())
        out = []
        for raw in raws:
            try:
                cand = Candidate.from_dict(raw)
            except Exception:  # noqa: BLE001
                continue
            if cand.vacancy_id == vacancy_id:
                out.append(cand)
        return sorted(out, key=lambda c: c.created_at)

    def list_all_candidates(self) -> list[Candidate]:
        """Every candidate across every queue, one pass."""
        with self._lock:
            raws = list(self._load()["candidates"].values())
        out = []
        for raw in raws:
            try:
                out.append(Candidate.from_dict(raw))
            except Exception:  # noqa: BLE001
                continue
        return sorted(out, key=lambda c: c.created_at)

    def search_candidates(self, query: str = "", *,
                          vacancy_id: str = "", stage: str = "",
                          tier: str = "", skill: str = "",
                          min_score: float | None = None,
                          limit: int = 50) -> list[Candidate]:
        """Search/filter candidates, best score first.

        Query matches name/email/skills/location/CV text; filters
        narrow by vacancy/stage/tier/skill/score floor.
        """
        needle = _clean_str(query).casefold()
        pool = (self.list_candidates(vacancy_id) if vacancy_id
                else self.list_all_candidates())
        out = []
        for cand in pool:
            if stage and cand.stage != stage:
                continue
            if tier and cand.tier != tier.upper():
                continue
            if skill and skill.casefold() not in {
                    s.casefold() for s in cand.skills}:
                continue
            if min_score is not None and cand.score < min_score:
                continue
            if needle:
                haystack = " ".join((
                    cand.name, cand.email, cand.location,
                    " ".join(cand.skills), cand.cv_text)).casefold()
                if needle not in haystack:
                    continue
            out.append(cand)
        out.sort(key=lambda c: (-c.score, c.created_at))
        return out[:max(1, int(limit))]

    def shortlist(self, vacancy_id: str, *, limit: int = 10,
                  include_terminal: bool = False) -> list[Candidate]:
        """A vacancy's best live candidates, score order."""
        self._require_vacancy(vacancy_id)
        pool = [c for c in self.list_candidates(vacancy_id)
                if include_terminal or c.stage not in TERMINAL_STAGES]
        pool.sort(key=lambda c: (-c.score, c.created_at))
        return pool[:max(1, int(limit))]

    def update_candidate(self, candidate_id: str, *,
                         retier: bool = True,
                         now: float | None = None,
                         **fields: Any) -> Candidate:
        """Update candidate fields and (by default) re-tier in place."""
        allowed = {"name", "email", "phone", "location", "years",
                   "skills", "cv_text", "cv_artifact_id", "cv_url",
                   "assignee", "source"}
        unknown = set(fields) - allowed
        if unknown:
            raise RecruitmentError(
                f"unknown candidate fields {sorted(unknown)}")
        ts = time.time() if now is None else now
        with recorded("update_candidate", detail=candidate_id):
            with self._write_txn() as data:
                raw = data["candidates"].get(candidate_id or "")
                if not raw:
                    raise RecruitmentError(
                        f"unknown candidate {candidate_id!r}")
                cand = Candidate.from_dict(raw)
                for key, value in fields.items():
                    if key == "skills":
                        value = _clean_skills(value)
                    elif key == "years":
                        value = float(value or 0)
                    elif key == "cv_text":
                        value = str(value or "")
                    else:
                        value = _clean_str(value)
                        if key == "name" and not value:
                            raise RecruitmentError(
                                "a candidate needs a name")
                    setattr(cand, key, value)
                cand.updated_at = ts
                cand.history.append({
                    "event": "updated", "at": ts,
                    "note": ",".join(sorted(fields))})
                if retier:
                    vac = self._require_vacancy(cand.vacancy_id, data)
                    self._tier_into(cand, vac, ts)
                data["candidates"][cand.id] = cand.to_dict()
                self._audit(data, "update_candidate", cand.id,
                            ",".join(sorted(fields)))
            return cand

    def move_stage(self, candidate_id: str, stage: str, *,
                   note: str = "", now: float | None = None) -> Candidate:
        """Move a candidate to any pipeline stage (owner override:
        any stage → any stage, terminal included, always recorded)."""
        stage = _clean_str(stage).lower()
        if stage not in PIPELINE_STAGES:
            raise RecruitmentError(
                f"unknown stage {stage!r} "
                f"(stages: {', '.join(PIPELINE_STAGES)})")
        ts = time.time() if now is None else now
        with recorded("move_stage", detail=f"{candidate_id}->{stage}"):
            with self._write_txn() as data:
                raw = data["candidates"].get(candidate_id or "")
                if not raw:
                    raise RecruitmentError(
                        f"unknown candidate {candidate_id!r}")
                cand = Candidate.from_dict(raw)
                previous = cand.stage
                cand.stage = stage
                cand.stage_updated_at = ts
                cand.updated_at = ts
                cand.history.append({
                    "event": "stage", "at": ts, "from": previous,
                    "to": stage, "note": _clean_str(note)})
                data["candidates"][cand.id] = cand.to_dict()
                self._audit(data, "move_stage", cand.id,
                            f"{previous}->{stage}")
            return cand

    def add_note(self, candidate_id: str, note: str, *,
                 now: float | None = None) -> Candidate:
        """Append a note to a candidate's history (append-only)."""
        note = _clean_str(note)
        if not note:
            raise RecruitmentError("a note needs text")
        ts = time.time() if now is None else now
        with recorded("add_note", detail=candidate_id):
            with self._write_txn() as data:
                raw = data["candidates"].get(candidate_id or "")
                if not raw:
                    raise RecruitmentError(
                        f"unknown candidate {candidate_id!r}")
                cand = Candidate.from_dict(raw)
                cand.history.append(
                    {"event": "note", "at": ts, "note": note})
                cand.updated_at = ts
                data["candidates"][cand.id] = cand.to_dict()
                self._audit(data, "add_note", cand.id, note[:80])
            return cand

    def remove_candidate(self, candidate_id: str) -> bool:
        with recorded("remove_candidate",
                      detail=str(candidate_id)) as outcome:
            with self._write_txn() as data:
                if candidate_id not in data["candidates"]:
                    outcome["success"] = False
                    return False
                del data["candidates"][candidate_id]
                self._audit(data, "remove_candidate", candidate_id)
            return True

    def _retier_in(self, data: dict[str, Any], vac: Vacancy, *,
                   now: float | None = None) -> int:
        """Re-tier one vacancy's queue inside an open transaction."""
        ts = time.time() if now is None else now
        cands = [Candidate.from_dict(raw)
                 for raw in data["candidates"].values()
                 if isinstance(raw, dict)
                 and raw.get("vacancy_id") == vac.id]
        if len(cands) >= 32:
            try:
                from ..core.lanes import PriorityLaneExecutor, STANDARD
                from .operations import workers

                with PriorityLaneExecutor(
                        workers=workers(),
                        thread_name_prefix="nm-recruit-retier", work_kind="unknown") as lanes:
                    futures = [lanes.submit(
                        tier_candidate, cand, vac, priority=STANDARD,
                        key=f"recruit-retier-{cand.id}")
                        for cand in cands]
                    results = [f.result() for f in futures]
                for cand, result in zip(cands, results):
                    cand.score, cand.tier = result.score, result.tier
                    cand.tier_reasons = list(result.reasons)
                    cand.history.append({
                        "event": "tiered", "at": ts,
                        "tier": result.tier, "score": result.score})
                    cand.updated_at = ts
            except Exception:  # noqa: BLE001 - inline fallback
                for cand in cands:
                    self._tier_into(cand, vac, ts)
                    cand.updated_at = ts
        else:
            for cand in cands:
                self._tier_into(cand, vac, ts)
                cand.updated_at = ts
        for cand in cands:
            data["candidates"][cand.id] = cand.to_dict()
        return len(cands)

    def retier_vacancy(self, vacancy_id: str, *,
                       now: float | None = None) -> int:
        """Re-tier a whole queue against current requirements, one save."""
        with recorded("retier_vacancy", detail=vacancy_id):
            with self._write_txn() as data:
                vac = self._require_vacancy(vacancy_id, data)
                count = self._retier_in(data, vac, now=now)
                self._audit(data, "retier_vacancy", vacancy_id,
                            f"candidates={count}")
            return count

    def duplicate_people(self) -> list[dict[str, Any]]:
        """Same person (dedupe key) present in multiple vacancies."""
        by_key: dict[str, list[Candidate]] = {}
        for cand in self.list_all_candidates():
            key = _dedupe_key(cand.email, cand.phone, cand.cv_url,
                              cand.name)
            if key:
                by_key.setdefault(key, []).append(cand)
        return [{"key": key,
                 "candidates": [{"id": c.id, "name": c.name,
                                 "vacancy_id": c.vacancy_id,
                                 "stage": c.stage} for c in group]}
                for key, group in sorted(by_key.items())
                if len({c.vacancy_id for c in group}) > 1]

    # ── derived views ────────────────────────────────────────────
    def stats(self, vacancy_id: str) -> dict[str, Any]:
        """One vacancy's numbers from its own queue only."""
        vac = self._require_vacancy(vacancy_id)
        cands = self.list_candidates(vacancy_id)
        counts = {"A": 0, "B": 0, "C": 0, "D": 0}
        stages = {stage: 0 for stage in PIPELINE_STAGES}
        for cand in cands:
            if cand.tier in counts:
                counts[cand.tier] += 1
            if cand.stage in stages:
                stages[cand.stage] += 1
        return {
            "queue_depth": len(cands),
            "tier_counts": counts,
            "stage_counts": stages,
            "scraped_count": vac.scraped_count,
            "last_scrape_at": vac.last_scrape_at,
            "last_scrape_result": vac.last_scrape_result,
            "last_scrape_error": vac.last_scrape_error,
        }

    def all_stats(self) -> dict[str, dict[str, Any]]:
        """Every vacancy's stats in ONE pass over the data.

        The board/tool used to reload + rescan per vacancy; this is
        the pipeline-stage view the whole department shares.
        """
        with self._lock:
            data = self._load()
            vacancies = [Vacancy.from_dict(raw) for raw in
                         data["vacancies"].values()
                         if isinstance(raw, dict)]
            candidates = [Candidate.from_dict(raw) for raw in
                          data["candidates"].values()
                          if isinstance(raw, dict)]
        out: dict[str, dict[str, Any]] = {}
        for vac in vacancies:
            out[vac.id] = {
                "queue_depth": 0,
                "tier_counts": {"A": 0, "B": 0, "C": 0, "D": 0},
                "stage_counts": {s: 0 for s in PIPELINE_STAGES},
                "scraped_count": vac.scraped_count,
                "last_scrape_at": vac.last_scrape_at,
                "last_scrape_result": vac.last_scrape_result,
                "last_scrape_error": vac.last_scrape_error,
            }
        for cand in candidates:
            entry = out.get(cand.vacancy_id)
            if entry is None:
                continue
            entry["queue_depth"] += 1
            if cand.tier in entry["tier_counts"]:
                entry["tier_counts"][cand.tier] += 1
            if cand.stage in entry["stage_counts"]:
                entry["stage_counts"][cand.stage] += 1
        return out

    def funnel(self, vacancy_id: str = "", *,
               now: float | None = None) -> dict[str, Any]:
        """Pipeline funnel: stage counts, conversion, stale, sources.

        Whole-department when ``vacancy_id`` is empty, one vacancy
        otherwise.  Stale = live candidate untouched in its stage
        for 14+ days (reported, never auto-moved).
        """
        now = time.time() if now is None else now
        pool = (self.list_candidates(vacancy_id) if vacancy_id
                else self.list_all_candidates())
        stages = {stage: 0 for stage in PIPELINE_STAGES}
        sources: dict[str, int] = {}
        tiers = {"A": 0, "B": 0, "C": 0, "D": 0}
        stale = []
        for cand in pool:
            if cand.stage in stages:
                stages[cand.stage] += 1
            sources[cand.source] = sources.get(cand.source, 0) + 1
            if cand.tier in tiers:
                tiers[cand.tier] += 1
            if cand.stage not in TERMINAL_STAGES:
                age_days = (now - (cand.stage_updated_at
                                   or cand.created_at)) / 86400
                if age_days >= 14:
                    stale.append({"id": cand.id, "name": cand.name,
                                  "vacancy_id": cand.vacancy_id,
                                  "stage": cand.stage,
                                  "age_days": int(age_days)})
        total = len(pool)
        reached = {}
        order = PIPELINE_STAGES[:6]  # intake..hired funnel spine
        for i, stage in enumerate(order):
            # Reached = currently at this stage or any later spine
            # stage (terminal exits counted at their exit only).
            reached[stage] = sum(stages[s] for s in order[i:])
        conversion = {}
        for earlier, later in zip(order, order[1:]):
            conversion[f"{earlier}->{later}"] = (
                round(reached[later] / reached[earlier], 4)
                if reached[earlier] else None)
        return {
            "vacancy_id": vacancy_id or None,
            "total": total,
            "stage_counts": stages,
            "reached": reached,
            "conversion": conversion,
            "tier_counts": tiers,
            "sources": sources,
            "stale": sorted(stale, key=lambda r: -r["age_days"]),
        }

    # ── export / restore / backup ────────────────────────────────
    def export_all(self) -> dict[str, Any]:
        """Whole-department export payload (backup/migration/audit)."""
        with self._lock:
            data = copy.deepcopy(self._load())
        return {"schema": "nomorals.recruitment.export/v1",
                "version": 1, "exported_at": time.time(), **data}

    def restore(self, payload: dict[str, Any], *,
                replace: bool = False) -> dict[str, Any]:
        """Restore an export payload atomically; merge or replace."""
        if not isinstance(payload, dict) or not isinstance(
                payload.get("vacancies"), dict) or not isinstance(
                payload.get("candidates"), dict):
            record_outcome("restore", False, detail="malformed payload")
            raise RecruitmentError(
                "restore payload needs vacancies + candidates mappings")
        for vid, raw in payload["vacancies"].items():
            if not isinstance(raw, dict) or not Vacancy.from_dict(raw).id:
                raise RecruitmentError(f"vacancy {vid!r} is malformed")
        for cid, raw in payload["candidates"].items():
            if not isinstance(raw, dict) or not Candidate.from_dict(raw).id:
                raise RecruitmentError(f"candidate {cid!r} is malformed")
        with recorded("restore", detail=f"replace={replace}"):
            with self._write_txn() as data:
                if replace:
                    data["vacancies"] = {}
                    data["candidates"] = {}
                data["vacancies"].update(
                    copy.deepcopy(payload["vacancies"]))
                data["candidates"].update(
                    copy.deepcopy(payload["candidates"]))
                self._audit(data, "restore", "",
                            f"vacancies={len(payload['vacancies'])} "
                            f"candidates={len(payload['candidates'])}")
                totals = {"vacancies": len(data["vacancies"]),
                          "candidates": len(data["candidates"])}
            return totals

    def backup(self, destination: Path | str) -> Path:
        """Write a whole-department backup file atomically."""
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(destination.parent),
                                   prefix=".recruit-backup-",
                                   suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(self.export_all(), handle, indent=1)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, destination)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        record_outcome("backup", True, detail=str(destination))
        return destination
