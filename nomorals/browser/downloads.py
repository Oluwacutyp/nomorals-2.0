"""Browser download queue, wired to the existing downloader stack.

Jobs queue up, run through the real downloader, resume after interruption,
and get integrity-checked. The transport priority is honest and visible
in every job's ``backend`` field:

1. ``nomorals.media.download_kit.ResumeDownloader`` when importable —
   Range resume with ETag/Last-Modified validator checks (a changed file
   restarts from byte 0, never splices) plus a sha256 of the result.
2. ``urllib`` fallback with the same validator discipline when the kit
   is not importable — implemented here, not claimed to be the kit.

Integrity: when a job carries ``expected_sha256``, the finished file's
hash must match or the job fails with ``integrity_mismatch`` — a
mismatched file is never reported as done. Every completed job is also
appended to the kit's ``IntegrityLedger`` when available.

A custom ``fetcher`` callable (``(job_dict) -> dict``) may be injected —
tests use it; production uses the downloader wiring above. The queue
persists to JSON so jobs survive a restart.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..core.logging_setup import get_logger
from ..core.ids import ulid_now
from .failures import record_failure

__all__ = [
    "DownloadError",
    "DownloadJob",
    "DownloadQueue",
    "sha256_file",
    "JOB_QUEUED",
    "JOB_RUNNING",
    "JOB_DONE",
    "JOB_FAILED",
    "JOB_PAUSED",
]

_log = get_logger(__name__)

JOB_QUEUED = "queued"
JOB_RUNNING = "running"
JOB_DONE = "done"
JOB_FAILED = "failed"
JOB_PAUSED = "paused"

#: Backends the queue can honestly report.
BACKEND_KIT = "download_kit.ResumeDownloader"
BACKEND_FALLBACK = "urllib-fallback"


class DownloadError(ValueError):
    """A download job failed (fetch error, integrity mismatch, bad job)."""


def sha256_file(path: str | Path) -> str:
    """sha256 hex of a file, streamed (never loads the whole file)."""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _try_import_kit() -> tuple[Any | None, Any | None]:
    """(ResumeDownloader class, IntegrityLedger class) or (None, None).

    Import failure is a normal, reported condition — never a crash.
    """
    try:
        from ..media.download_kit import IntegrityLedger, ResumeDownloader
    except Exception as exc:  # noqa: BLE001 - optional dependency
        _log.debug("download queue: download_kit unavailable: %s", exc)
        return None, None
    return ResumeDownloader, IntegrityLedger


@dataclass
class DownloadJob:
    """One queued download."""

    job_id: str = ""
    url: str = ""
    dest: str = ""
    #: The download type whose acceptance contract the finished
    #: file must pass before the job may read ``done`` (Play &
    #: Downloads Phase 2): song/video/image/document/book/archive/
    #: software/web_capture — "" means the generic file contract
    #: (exists, non-zero bytes).
    kind: str = ""
    status: str = JOB_QUEUED
    bytes_downloaded: int = 0
    total_bytes: int = 0
    sha256: str = ""
    expected_sha256: str = ""
    error: str = ""
    attempts: int = 0
    backend: str = ""
    resumed: bool = False
    created_at: float = 0.0
    updated_at: float = 0.0
    #: Scheduling priority (>=10 = owner: runs first, aging applies
    #: below the owner band so background downloads never starve).
    priority: int = 0

    def validate(self) -> list[str]:
        errs: list[str] = []
        if not (self.url or "").strip():
            errs.append("url is required")
        elif not self.url.startswith(("http://", "https://")):
            errs.append(f"url must be http(s), got {self.url!r}")
        if not (self.dest or "").strip():
            errs.append("dest is required")
        if self.expected_sha256 and len(self.expected_sha256) != 64:
            errs.append("expected_sha256 must be a 64-char hex digest")
        return errs

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "DownloadJob":
        raw = dict(raw or {})
        job = cls()
        for key in asdict(cls()).keys():
            if key in raw:
                setattr(job, key, raw[key])
        job.bytes_downloaded = int(job.bytes_downloaded or 0)
        job.total_bytes = int(job.total_bytes or 0)
        job.attempts = int(job.attempts or 0)
        job.created_at = float(job.created_at or 0.0)
        job.updated_at = float(job.updated_at or 0.0)
        try:
            job.priority = int(job.priority or 0)
        except (TypeError, ValueError):
            job.priority = 0
        return job


class DownloadQueue:
    """A persistent queue of download jobs.

    ``fetcher`` (optional) overrides the transport for one job run:
    ``fetcher(job_dict) -> {"ok": bool, "path": str, "size_bytes": int,
    "sha256": str, "resumed": bool, "error": str, "backend": str}``.
    When no fetcher is given, the downloader wiring runs.
    """

    def __init__(
        self,
        queue_path: str | Path | None = None,
        *,
        fetcher: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        ledger_path: str | Path | None = None,
    ) -> None:
        self.queue_path = Path(queue_path).expanduser() if queue_path else None
        self.fetcher = fetcher
        self._ledger_path = Path(ledger_path).expanduser() if ledger_path else None
        self.jobs: dict[str, DownloadJob] = {}
        self._lock = threading.RLock()
        self.stats = {"enqueued": 0, "done": 0, "failed": 0,
                      "paused": 0, "bytes": 0}
        if self.queue_path is not None and self.queue_path.is_file():
            self._load_from_disk()

    # -- persistence --------------------------------------------------------
    def _persist(self) -> None:
        if self.queue_path is None:
            return
        with self._lock:
            self.queue_path.parent.mkdir(parents=True, exist_ok=True)
            # Unique tmp per writer: parallel run_all workers used to
            # share one .tmp path and could replace the queue file
            # with another worker's half-written payload.
            tmp = self.queue_path.with_suffix(
                self.queue_path.suffix
                + f".tmp{os.getpid()}.{threading.get_ident()}")
            payload = {"version": 1,
                       "jobs": [j.to_dict() for j in self.jobs.values()]}
            data = json.dumps(payload, indent=2, sort_keys=True)
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            tmp.replace(self.queue_path)

    def _load_from_disk(self) -> None:
        assert self.queue_path is not None
        try:
            raw = json.loads(self.queue_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise DownloadError(f"corrupt download queue {self.queue_path}: {exc}") from exc
        for item in (raw or {}).get("jobs") or []:
            if not isinstance(item, dict):
                continue  # corrupt entry: skip, never crash the queue
            job = DownloadJob.from_dict(item)
            if not job.job_id or job.job_id in self.jobs:
                continue  # empty/duplicate id would overwrite a job
            if job.status == JOB_RUNNING:
                # Died mid-download: the job is NOT done — it resumes.
                job.status = JOB_PAUSED
                job.error = "interrupted mid-download; will resume"
            self.jobs[job.job_id] = job

    # -- queue ops --------------------------------------------------------------
    def enqueue(self, url: str, dest: str | Path,
                *, expected_sha256: str = "",
                kind: str = "", priority: int = 0) -> DownloadJob:
        job = DownloadJob(
            job_id=ulid_now(), url=(url or "").strip(),
            dest=str(dest), expected_sha256=(expected_sha256 or "").strip().lower(),
            kind=(kind or "").strip().lower(),
            created_at=time.time(), updated_at=time.time(),
            priority=int(priority or 0))
        errs = job.validate()
        if errs:
            raise DownloadError("invalid download job: " + "; ".join(errs))
        with self._lock:
            dest_key = str(Path(job.dest).expanduser())
            for other in self.jobs.values():
                if other.status in (JOB_QUEUED, JOB_RUNNING, JOB_PAUSED) \
                        and str(Path(other.dest).expanduser()) == dest_key:
                    raise DownloadError(
                        f"dest {job.dest!r} already targeted by live "
                        f"job {other.job_id} — two writers to one file "
                        "would corrupt both")
            self.jobs[job.job_id] = job
            self.stats["enqueued"] += 1
            self._persist()
        return job

    def get(self, job_id: str) -> DownloadJob | None:
        with self._lock:
            return self.jobs.get(job_id)

    def list_jobs(self, status: str = "") -> list[DownloadJob]:
        with self._lock:
            jobs = list(self.jobs.values())
        if status:
            jobs = [j for j in jobs if j.status == status]
        return sorted(jobs, key=lambda j: j.created_at)

    def pause(self, job_id: str) -> DownloadJob:
        job = self.get(job_id)
        if job is None:
            raise DownloadError(f"unknown download job {job_id!r}")
        with self._lock:
            if job.status not in (JOB_QUEUED, JOB_RUNNING):
                raise DownloadError(f"cannot pause a {job.status} job")
            job.status = JOB_PAUSED
            job.updated_at = time.time()
            self.stats["paused"] += 1
            self._persist()
        return job

    # -- transport ---------------------------------------------------------------
    def _run_with_kit(self, job: DownloadJob) -> dict[str, Any]:
        """Fetch via download_kit.ResumeDownloader (Range resume +
        validator-checked restart + sha256)."""
        ResumeDownloader, _Ledger = _try_import_kit()
        if ResumeDownloader is None:  # pragma: no cover - import failure path
            raise DownloadError("download_kit unavailable")
        report = ResumeDownloader().download(job.url, job.dest)
        if not report.ok:
            return {"ok": False, "error": report.error or "resume download failed",
                    "backend": BACKEND_KIT, "resumed": bool(report.resumed)}
        return {"ok": True, "path": report.path, "size_bytes": report.size_bytes,
                "sha256": report.sha256, "resumed": bool(report.resumed),
                "backend": BACKEND_KIT}

    def _run_fallback(self, job: DownloadJob) -> dict[str, Any]:
        """urllib Range resume with the same validator discipline as the
        kit: a partial is only resumed when saved ETag/Last-Modified
        match the server's current validators; otherwise restart from 0.
        Never splices across a changed file."""
        dest = Path(job.dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        meta_path = dest.with_suffix(dest.suffix + ".resume.json")
        try:
            req = urllib.request.Request(
                job.url, method="HEAD",
                headers={"User-Agent": "NoMoralsBrowser/0.1 (download)"})
            with urllib.request.urlopen(req, timeout=20.0) as resp:
                validators = {"etag": resp.headers.get("ETag", ""),
                              "last_modified": resp.headers.get("Last-Modified", "")}
                try:
                    total = int(resp.headers.get("Content-Length") or 0)
                except (TypeError, ValueError):
                    total = 0
        except Exception as exc:
            return {"ok": False, "error": f"HEAD failed: {exc}",
                    "backend": BACKEND_FALLBACK}
        # Streaming throughout: the old fallback loaded the partial
        # AND the whole response into memory (partial + chunk), so a
        # large download OOMed exactly the small boxes that need
        # resume most.  Bytes move disk<->socket in 1MiB chunks.
        partial_len = dest.stat().st_size if dest.is_file() else 0
        saved: dict[str, Any] = {}
        if meta_path.is_file():
            try:
                saved = json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001 - unreadable meta = no proof
                saved = {}
        restarted = False
        if partial_len and (not saved
                            or saved.get("etag") != validators["etag"]
                            or saved.get("last_modified")
                            != validators["last_modified"]):
            partial_len, restarted = 0, True  # never splice blind
        start = partial_len
        if total and start >= total and partial_len:
            return {"ok": True, "path": str(dest),
                    "size_bytes": partial_len,
                    "sha256": sha256_file(dest),
                    "resumed": False, "backend": BACKEND_FALLBACK}
        headers = {"User-Agent": "NoMoralsBrowser/0.1 (download)"}
        if start:
            headers["Range"] = f"bytes={start}-"
        written = start
        try:
            req = urllib.request.Request(job.url, headers=headers)
            with urllib.request.urlopen(req, timeout=60.0) as resp:
                if start and resp.status == 200:
                    # Server ignored Range: whole file incoming, the
                    # partial must be discarded, not prepended.
                    start, restarted, written = 0, True, 0
                mode = "ab" if start else "wb"
                with open(dest, mode) as fh:
                    while True:
                        try:
                            chunk = resp.read(1 << 20)
                            unsized = False
                        except TypeError:
                            # Resp-like without size: one read is the
                            # whole body by definition.
                            chunk = resp.read()
                            unsized = True
                        if not chunk:
                            break
                        fh.write(chunk)
                        written += len(chunk)
                        if unsized:
                            break
        except Exception as exc:
            try:
                meta_path.write_text(json.dumps(validators),
                                     encoding="utf-8")
            except OSError as _exc:
                record_failure("downloads._run_fallback#2", _exc)
            return {"ok": False, "error": f"fetch failed: {exc}",
                    "backend": BACKEND_FALLBACK}
        try:
            meta_path.unlink(missing_ok=True)
        except OSError as _exc:
            record_failure("downloads._run_fallback", _exc)
        return {"ok": True, "path": str(dest), "size_bytes": written,
                "sha256": sha256_file(dest),
                "resumed": start > 0 and not restarted,
                "backend": BACKEND_FALLBACK}

    def _record_ledger(self, job: DownloadJob) -> None:
        """Append to the kit's IntegrityLedger when available. Best-effort
        — a ledger failure must not fail a good download."""
        _, Ledger = _try_import_kit()
        if Ledger is None:
            return
        try:
            Ledger(self._ledger_path).append(
                url=job.url, sha256=job.sha256,
                size_bytes=job.bytes_downloaded, source="browser-downloads",
                dest=job.dest)
        except Exception as exc:  # noqa: BLE001 - ledger is bookkeeping
            _log.debug("integrity ledger append failed: %r", exc)

    def _learn(self, job: DownloadJob, success: bool, *,
               started: float | None = None,
               detail: str = "") -> None:
        try:
            from .department import record_browser_outcome
            record_browser_outcome(
                "download", success,
                status=None if success else "errored",
                detail=detail or job.error[:200],
                latency_ms=((time.monotonic() - started) * 1000.0
                            if started else None))
        except Exception:  # noqa: BLE001 - learning never breaks work
            pass

    # -- execution ---------------------------------------------------------------
    def run_job(self, job_id: str) -> DownloadJob:
        """Run one job to completion (done/failed). Resume semantics:
        a paused or interrupted job re-runs from its partial file."""
        job = self.get(job_id)
        if job is None:
            raise DownloadError(f"unknown download job {job_id!r}")
        with self._lock:
            if job.status == JOB_DONE:
                return job
            if job.status not in (JOB_QUEUED, JOB_PAUSED, JOB_FAILED):
                raise DownloadError(f"cannot run a {job.status} job")
            # Atomic claim: two concurrent run_job calls for one job
            # used to both run the transport to the same dest.
            job.status = JOB_RUNNING
            job.attempts += 1
            job.error = ""
            job.updated_at = time.time()
            self._persist()
        started = time.monotonic()
        try:
            if self.fetcher is not None:
                outcome = self.fetcher(job.to_dict())
            else:
                ResumeDownloader, _ = _try_import_kit()
                if ResumeDownloader is not None:
                    outcome = self._run_with_kit(job)
                else:
                    outcome = self._run_fallback(job)
        except Exception as exc:  # noqa: BLE001 - a transport crash is a job failure
            job.status = JOB_FAILED
            job.error = f"transport error: {exc}"
            job.updated_at = time.time()
            self._persist()
            return job
        if not isinstance(outcome, dict) or not outcome.get("ok"):
            job.status = JOB_FAILED
            job.error = str((outcome or {}).get("error") or "download failed")
            job.backend = str((outcome or {}).get("backend") or job.backend)
            job.updated_at = time.time()
            self._persist()
            return job
        job.backend = str(outcome.get("backend") or job.backend)
        job.resumed = bool(outcome.get("resumed"))
        job.bytes_downloaded = int(outcome.get("size_bytes") or 0)
        # Integrity: recompute the hash from the finished file — never
        # trust a transport-reported digest for the verdict.
        path = outcome.get("path") or job.dest
        try:
            actual = sha256_file(path)
        except OSError as exc:
            job.status = JOB_FAILED
            job.error = f"finished file unreadable for integrity check: {exc}"
            job.updated_at = time.time()
            self._persist()
            return job
        job.sha256 = actual
        if job.expected_sha256 and job.expected_sha256 != actual:
            job.status = JOB_FAILED
            job.error = ("integrity_mismatch: sha256 of finished file "
                         f"{actual[:16]}… != expected {job.expected_sha256[:16]}…")
            job.updated_at = time.time()
            self._persist()
            return job
        # Acceptance (Play & Downloads Phase 2): a finished file
        # that fails its type's contract — zero bytes, an HTML error
        # page for a media job, a corrupt archive — is a FAILED job,
        # never a done one.  The hash matching only proves the bytes
        # are the bytes that arrived; the contract proves they are
        # the thing that was asked for.
        try:
            from ..media.download_orchestrator import accept_artifact

            acc = accept_artifact(str(path), job.kind or "file")
        except Exception as exc:  # noqa: BLE001 - a contract crash is data
            acc = None
            job.status = JOB_FAILED
            job.error = f"acceptance check crashed: {exc}"
            job.updated_at = time.time()
            self._persist()
            return job
        if acc is not None and not acc.ok:
            job.status = JOB_FAILED
            job.error = f"acceptance: {acc.reason}"
            job.updated_at = time.time()
            self._persist()
            return job
        with self._lock:
            if job.status == JOB_PAUSED:
                # Paused while running: the owner's pause wins over
                # the transport finishing — record progress, stay
                # paused, resume() will verify/complete it.
                job.updated_at = time.time()
                self._persist()
                return job
            job.status = JOB_DONE
            job.error = ""
            job.updated_at = time.time()
            self.stats["done"] += 1
            self.stats["bytes"] += job.bytes_downloaded
            self._persist()
        self._record_ledger(job)
        self._learn(job, True, started=started)
        return job

    def resume(self, job_id: str) -> DownloadJob:
        """Re-run a paused/failed job (same as run_job, but refuses to
        re-run a finished one — resume means continue, not redo)."""
        job = self.get(job_id)
        if job is None:
            raise DownloadError(f"unknown download job {job_id!r}")
        if job.status == JOB_DONE:
            return job
        if job.status not in (JOB_PAUSED, JOB_FAILED, JOB_QUEUED):
            raise DownloadError(f"cannot resume a {job.status} job")
        return self.run_job(job_id)

    def run_all(self, *, workers: int = 4) -> list[DownloadJob]:
        """Run every queued/paused job, parallel and fair.

        Order: owner priority first, then effective priority with
        aging (+1 per 10 min waited, capped below the owner band),
        then enqueue order.  ``workers`` threads run jobs
        concurrently (0 = unlimited, 1 = serial): one slow download
        no longer blocks every other job behind it.  Results return
        in scheduled order.
        """
        jobs = self.list_jobs(JOB_QUEUED) + self.list_jobs(JOB_PAUSED)
        now = time.time()
        def eff(j: DownloadJob) -> float:
            aged = j.priority + min(9.0, max(0.0, now - j.created_at)
                                    / 600.0)
            return aged if j.priority >= 10 else min(9.0, aged)
        jobs.sort(key=lambda j: (-eff(j), j.created_at))
        if not jobs:
            return []
        width = len(jobs) if workers == 0 else max(1, int(workers))
        if width <= 1:
            return [self.run_job(j.job_id) for j in jobs]
        from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=min(width, len(jobs)),
                                thread_name_prefix="nm-downloads",
                                work_kind="io") as pool:
            return list(pool.map(lambda j: self.run_job(j.job_id), jobs))

    def queue_stats(self) -> dict[str, Any]:
        with self._lock:
            by_status: dict[str, int] = {}
            for j in self.jobs.values():
                by_status[j.status] = by_status.get(j.status, 0) + 1
            return {"jobs": len(self.jobs), "by_status": by_status,
                    **self.stats}

    def verify(self, job_id: str) -> tuple[bool, str]:
        """Recompute the finished file's hash and compare with the
        recorded one. Returns (ok, reason). Never raises."""
        job = self.get(job_id)
        if job is None:
            return False, f"unknown download job {job_id!r}"
        if job.status != JOB_DONE:
            return False, f"job is {job.status}, not done"
        try:
            actual = sha256_file(job.dest)
        except OSError as exc:
            return False, f"file unreadable: {exc}"
        if actual != job.sha256:
            return False, "hash mismatch — file changed since download"
        return True, "hash matches recorded sha256"
