"""Background job model for media editing — parallel lanes, no starving.

Images edit synchronously (fast). Video/render ops enqueue a
:class:`MediaJob` and run on a parallel worker pool (machine-sized,
owner-pinnable via ``NM_MEDIA_EDIT_JOB_WORKERS``): independent jobs
never queue serially behind one long render.  Lanes: ``interactive``
(owner work — jumps the queue and may use every worker),
``standard``, ``background`` (may never occupy the last worker, so
the owner always has a lane; aging promotes waiting work so
background is delayed under load, never starved forever).
Completion records the artifact path plus any error, and every
terminal job teaches the department under its true label
(done=success, failed=errored, cancelled=stale).  Artifacts live
under an ``edited/`` directory next to the source — originals are
never overwritten.

When the manager is given a database, every job also lands in the
durable ``media_job_records`` table (:class:`MediaJobRecordStore`,
doc 18 P1): written at submit and on every status transition, so a
process that dies mid-render leaves a record stuck at its last
state — exactly what the outcome steward's render adapter reads.
Record writes are evidence, never a gate: a failed write is recorded
via :func:`record_failure` and the job proceeds unchanged.
"""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from ..core.failures import record_failure
from ..core.ids import new_id
from ..core.logging_setup import get_logger
from .images import MediaEditError

_log = get_logger(__name__)


class _JobCancelled(Exception):
    """Internal: the progress callback noticed a cancel request."""


_RECORD_DDL = """
CREATE TABLE IF NOT EXISTS media_job_records (
  job_id TEXT PRIMARY KEY,
  kind TEXT NOT NULL DEFAULT '',
  label TEXT NOT NULL DEFAULT '',
  backend TEXT NOT NULL DEFAULT '',
  input_ref TEXT NOT NULL DEFAULT '',
  output_ref TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT '',
  error TEXT NOT NULL DEFAULT '',
  cancel_requested_at REAL NOT NULL DEFAULT 0,
  created_at REAL NOT NULL DEFAULT 0,
  started_at REAL NOT NULL DEFAULT 0,
  finished_at REAL NOT NULL DEFAULT 0,
  updated_at REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_media_job_records_status
  ON media_job_records(status, updated_at);
"""


class MediaJobRecordStore:
    """Durable per-job records for media edit/render jobs (doc 18 P1).

    Runtime-created table over the shared ``Database`` (Batch B
    pattern — DDL in code, migrations untouched). One row per job,
    upserted at submit and on every status transition; the row
    carries the job's identity + outcome summary only — never the
    raw result payload.
    """

    def __init__(self, db: Any) -> None:
        self.db = db
        self.db.executescript(_RECORD_DDL)

    def record(self, snapshot: dict[str, Any]) -> None:
        self.db.execute(
            "INSERT INTO media_job_records (job_id, kind, label,"
            " backend, input_ref, output_ref, status, error,"
            " cancel_requested_at, created_at, started_at,"
            " finished_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?,"
            " ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(job_id) DO UPDATE SET kind = excluded.kind,"
            " label = excluded.label, backend = excluded.backend,"
            " input_ref = excluded.input_ref,"
            " output_ref = excluded.output_ref,"
            " status = excluded.status, error = excluded.error,"
            " cancel_requested_at = excluded.cancel_requested_at,"
            " started_at = excluded.started_at,"
            " finished_at = excluded.finished_at,"
            " updated_at = excluded.updated_at",
            (snapshot["job_id"], snapshot["kind"], snapshot["label"],
             snapshot["backend"], snapshot["input_ref"],
             snapshot["output_ref"], snapshot["status"],
             snapshot["error"], snapshot["cancel_requested_at"],
             snapshot["created_at"], snapshot["started_at"],
             snapshot["finished_at"], snapshot["updated_at"]))

    def get(self, job_id: str) -> dict[str, Any] | None:
        return self.db.query_one(
            "SELECT * FROM media_job_records WHERE job_id = ?",
            (job_id,))

    def recent(self, limit: int = 20) -> list[dict[str, Any]]:
        return self.db.query(
            "SELECT * FROM media_job_records"
            " ORDER BY created_at DESC LIMIT ?", (int(limit),))


@dataclass
class MediaJob:
    id: str
    kind: str  # "image" | "video"
    label: str
    status: str = "queued"  # queued|running|done|failed|cancelled
    progress: float | None = None  # 0.0..1.0 while running
    input_ref: str = ""
    output_ref: str = ""
    backend: str = ""  # "" = current behavior; "comfy"|"auto" = gen routing hint
    priority: str = "standard"  # interactive | standard | background
    work_kind: str = "unknown"  # io|cpu|blocking_native|unknown
    result: dict[str, Any] = field(default_factory=dict)
    error: str = ""
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "label": self.label,
            "status": self.status,
            "progress": self.progress,
            "input_ref": self.input_ref,
            "output_ref": self.output_ref,
            "backend": self.backend,
            "priority": self.priority,
            "work_kind": self.work_kind,
            "result": self.result,
            "error": self.error,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "elapsed": (round((self.finished_at or time.time())
                              - (self.started_at or self.created_at), 2)
                        if self.status in ("running", "done", "failed") else None),
        }


LANES = {"interactive": 0, "standard": 10, "background": 20}


def _ffmpeg_entry(args: list[str], output: str,
                  timeout: float | None = None) -> dict[str, Any]:
    """Picklable ffmpeg entrypoint (module-level, plain args).

    Declared io below: the caller waits on pipes while the ffmpeg
    child burns CPU in its own process.
    """
    from .videos import run_ffmpeg
    result = run_ffmpeg(list(args), timeout=timeout)
    return {**result, "output": output}


from ..core.lanes import declare_work_kind as _declare_work_kind

_declare_work_kind(_ffmpeg_entry, "io")
del _declare_work_kind


def resolve_job_workers(explicit: int | None = None) -> int:
    """Worker lanes: owner pin (arg/env) wins exactly; else adaptive
    machine sizing (>=4).  Sizing adapts, capability never does."""
    if explicit is not None and int(explicit) > 0:
        return int(explicit)
    raw = os.environ.get("NM_MEDIA_EDIT_JOB_WORKERS", "").strip()
    if raw:
        try:
            value = int(float(raw))
        except (ValueError, OverflowError):
            value = 0
        if value > 0:
            return value
    return max(4, min(16, (os.cpu_count() or 4) * 2))


class JobManager:
    """In-process parallel job runner with owner lanes.

    Process-scoped: the live job objects do not survive restarts
    (the artifact files do; re-submit to redo) — but with a database
    attached, each job's durable record does
    (:class:`MediaJobRecordStore`).  ``workers=1`` remains available
    as an explicit owner pin (strict serial), never the default."""

    def __init__(self, db: Any = None,
                 workers: int | None = None) -> None:
        self._jobs: dict[str, MediaJob] = {}
        self._queue: list[str] = []
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._records: MediaJobRecordStore | None = None
        self.workers = resolve_job_workers(workers)
        self._running = 0
        self._running_background = 0
        self._counts = {"done": 0, "failed": 0, "cancelled": 0}
        if db is not None:
            self.attach_db(db)
        self._worker_threads = [
            threading.Thread(target=self._run, daemon=True,
                             name=f"media-jobs-{i}")
            for i in range(self.workers)]
        for thread in self._worker_threads:
            thread.start()
        # Back-compat handle (first worker).
        self._worker = self._worker_threads[0]

    def metrics(self) -> dict[str, Any]:
        with self._lock:
            queued = {}
            for job_id in self._queue:
                lane = self._jobs[job_id].priority
                queued[lane] = queued.get(lane, 0) + 1
            by_kind: dict[str, int] = {}
            for queued_job in self._jobs.values():
                by_kind[queued_job.work_kind] = \
                    by_kind.get(queued_job.work_kind, 0) + 1
            return {"workers": self.workers,
                    "work_kind_counts": by_kind,
                    "running": self._running,
                    "running_background": self._running_background,
                    "queued": queued,
                    "queued_total": len(self._queue),
                    "terminal": dict(self._counts),
                    "jobs_total": len(self._jobs)}

    def attach_db(self, db: Any) -> None:
        """Attach the durable record store (first db wins). Fail-open:
        a store that cannot be built is recorded, never raised."""
        if db is None or self._records is not None:
            return
        try:
            self._records = MediaJobRecordStore(db)
        except Exception as exc:  # noqa: BLE001 - records never gate
            record_failure("media_edit.jobs.record_store", exc)

    # -- durable records ------------------------------------------------------
    def _record(self, job: MediaJob) -> None:
        """Snapshot one job into its durable record. Callers hold
        ``self._lock`` (the worker's terminal writes do; submit and
        cancel build the snapshot under it too). Fail-open by design."""
        store = self._records
        if store is None:
            return
        try:
            store.record({
                "job_id": job.id,
                "kind": job.kind,
                "label": job.label[:200],
                "backend": job.backend,
                "input_ref": job.input_ref[:300],
                "output_ref": job.output_ref[:300],
                "status": job.status,
                "error": job.error[:300],
                "cancel_requested_at": float(
                    getattr(job, "_cancel_requested_at", 0.0) or 0.0),
                "created_at": job.created_at,
                "started_at": job.started_at or 0.0,
                "finished_at": job.finished_at or 0.0,
                "updated_at": time.time(),
            })
        except Exception as exc:  # noqa: BLE001 - fail-open by design
            record_failure("media_edit.jobs.record", exc)

    # -- public API ---------------------------------------------------------
    def submit(self, kind: str, label: str,
               fn: Callable[[Callable[[float], None]], dict[str, Any]],
               *, input_ref: str = "", backend: str = "",
               priority: str = "standard",
               work_kind: str = "") -> str:
        """Enqueue ``fn``. ``fn`` receives a progress callback and returns the
        op result dict (must include an ``output`` path on success).
        ``backend`` is a routing hint recorded on the job ("" = current
        behavior).

        ``work_kind=`` declares the job's physics for observability
        and routing decisions: closure jobs (the common render
        shape, bound to progress/cancel) run on these dedicated
        media lanes whatever the label — the label is truth, not a
        fake route. Picklable work that should really leave the
        lane goes through :meth:`submit_entrypoint`.
        """
        from ..core.lanes import declared_work_kind, normalize_work_kind
        canonical = (normalize_work_kind(work_kind) if work_kind
                     else declared_work_kind(fn) or "unknown")
        lane = priority if priority in LANES else "standard"
        job = MediaJob(id=new_id("mjob"), kind=kind, label=label,
                       input_ref=input_ref, backend=backend,
                       priority=lane, work_kind=canonical)
        job._fn = fn  # worker picks this up; not part of the dataclass state
        with self._lock:
            self._jobs[job.id] = job
            self._queue.append(job.id)
            self._record(job)
            self._cond.notify_all()
        _log.info("media job %s queued: %s", job.id, label)
        return job.id

    def submit_entrypoint(
            self, kind: str, label: str,
            entrypoint: Callable[..., dict[str, Any]],
            args: tuple = (), kwargs: dict[str, Any] | None = None,
            *, input_ref: str = "", backend: str = "",
            priority: str = "standard",
            work_kind: str = "") -> str:
        """Enqueue a picklable entrypoint by physics.

        Unlike closure jobs, ``entrypoint(*args, **kwargs)`` takes
        no progress callback, so declared cpu/blocking_native work
        really routes off-lane (process/mesh/sacrificial) while a
        media worker only waits; progress is coarse (0 → 1) and
        cancel is honoured before start / after finish, not
        mid-render. io/unknown entrypoints run on the media lane.
        A blocking closure is refused by the router, never run on
        a lane thread. Result must be a dict (``output`` on
        success), same contract as :meth:`submit`.
        """
        from ..core.lanes import declared_work_kind, normalize_work_kind
        canonical = (normalize_work_kind(work_kind) if work_kind
                     else declared_work_kind(entrypoint) or "unknown")
        call_kwargs = dict(kwargs or {})

        def _run(progress_cb: Callable[[float], None]
                 ) -> dict[str, Any]:
            progress_cb(0.0)
            if canonical in ("cpu", "blocking_native"):
                from ..core.lanes import route_declared_work
                future, _route = route_declared_work(
                    entrypoint, tuple(args), call_kwargs,
                    kind=canonical, label=f"media:{label}")
                assert future is not None
                result = future.result()
            else:
                result = entrypoint(*args, **call_kwargs)
            progress_cb(1.0)
            if not isinstance(result, dict):
                raise MediaEditError(
                    f"entrypoint {label!r} returned "
                    f"{type(result).__name__}, expected dict")
            return result

        return self.submit(kind, label, _run, input_ref=input_ref,
                           backend=backend, priority=priority,
                           work_kind=canonical)

    def submit_ffmpeg(self, label: str, args: list[str], *,
                      output: str = "", input_ref: str = "",
                      timeout: float | None = None,
                      priority: str = "standard") -> str:
        """Enqueue one ffmpeg render via the picklable entrypoint.

        ``run_ffmpeg`` is declared io: the worker waits on pipes
        while the ffmpeg child burns CPU in its own process.
        Progress is coarse on this door; closure renders that need
        streaming progress keep using :meth:`submit` with
        ``work_kind="blocking_native"`` as their truth label.
        """
        return self.submit_entrypoint(
            "video", label, _ffmpeg_entry,
            args=(list(args), output, timeout),
            input_ref=input_ref, priority=priority,
            work_kind="io")

    def submit_gen(self, label: str, op: str, params: dict[str, Any],
                   *, input_ref: str = "",
                   backend: str = "auto",
                   priority: str = "standard") -> str:
        """Enqueue a generative image job.

        ``op``: "txt2img" | "img2img" | "inpaint" | "generative_edit".
        ``params`` are the op's kwargs (prompt, image, ...). The backend is
        resolved at *run* time: "auto" picks ComfyUI when
        :func:`nomorals.media_edit.comfy.comfy_available` says so, else
        falls back to :func:`get_backend` (existing behavior — the ffmpeg /
        Pillow worker path is untouched). The chosen backend is recorded in
        the result dict; artifacts land in ``edited/`` next to the input
        (or ``./edited/`` when there is no input file).
        """
        from .generate import (op_generative_edit, op_img2img, op_inpaint,
                               op_txt2img)
        op_fns = {
            "txt2img": op_txt2img,
            "img2img": op_img2img,
            "inpaint": op_inpaint,
            "generative_edit": op_generative_edit,
        }
        op_fn = op_fns.get(op)
        if op_fn is None:
            raise MediaEditError(
                f"unknown gen op {op!r}; use one of {sorted(op_fns)}")
        cell: dict[str, str] = {}

        def _run(progress_cb: Callable[[float], None]) -> dict[str, Any]:
            from .comfy import comfy_available
            chosen = backend
            if chosen == "auto":
                ok, _reason = comfy_available()
                chosen = "comfy" if ok else ""
            p = dict(params)
            p["backend"] = chosen or None
            result = op_fn(**p)
            images = result if isinstance(result, list) else [result]
            from pathlib import Path as _Path
            from .images import save_image
            base = _Path(input_ref).parent if input_ref else _Path(".")
            out_dir = base / "edited"
            paths: list[str] = []
            for i, img in enumerate(images):
                out = out_dir / f"gen_{cell['id']}_{i}.png"
                save_image(img, out)
                paths.append(str(out))
            return {"output": paths[0] if len(paths) == 1 else paths,
                    "backend": chosen or "default",
                    "op": op}

        job_id = self.submit("image", label, _run, input_ref=input_ref,
                             backend=backend, priority=priority,
                             work_kind="io")
        cell["id"] = job_id
        return job_id

    def status(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise MediaEditError(f"unknown media job {job_id!r}")
            return job.as_dict()

    def list_jobs(self, limit: int | None = None) -> list[dict[str, Any]]:
        """Newest first. ``limit=None``/0 = all jobs (no hard cap);
        pass a positive limit to page."""
        with self._lock:
            jobs = sorted(self._jobs.values(),
                          key=lambda j: j.created_at, reverse=True)
            if limit:
                jobs = jobs[:limit]
            return [j.as_dict() for j in jobs]

    def wait(self, job_id: str,
             timeout: float | None = None) -> dict[str, Any]:
        """Block until the job finishes (for CLI/tests).

        ``timeout=None`` reads NM_MEDIA_EDIT_JOB_WAIT_TIMEOUT_S;
        0/unset = wait as long as the job takes (no hard cap)."""
        from .limits import job_wait_timeout_s
        if timeout is None:
            timeout = job_wait_timeout_s()
        deadline = time.time() + timeout if timeout else None
        with self._cond:
            while True:
                job = self._jobs.get(job_id)
                if job is None:
                    raise MediaEditError(
                        f"unknown media job {job_id!r}")
                if job.status in ("done", "failed", "cancelled"):
                    return job.as_dict()
                remaining = (None if deadline is None
                             else deadline - time.time())
                if remaining is not None and remaining <= 0:
                    raise MediaEditError(
                        f"timed out waiting for job {job_id}")
                self._cond.wait(remaining)

    def cancel(self, job_id: str) -> dict[str, Any]:
        """Cancel a queued or running job.

        Queued jobs are dropped before they start. Running jobs are
        asked to stop at their next progress report (cooperative — a job
        that never reports progress can't be interrupted mid-flight).
        Returns the job's status dict.
        """
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise MediaEditError(f"unknown media job {job_id!r}")
            if job.status == "queued":
                if job_id in self._queue:
                    self._queue.remove(job_id)
                self._finish_locked(job, "cancelled")
                _log.info("media job %s cancelled while queued", job_id)
            elif job.status == "running":
                job._cancel_requested = True  # worker notices at progress
                job._cancel_requested_at = time.time()
                self._record(job)
                _log.info("media job %s cancel requested (running)",
                          job_id)
            # done/failed/cancelled: no-op, still report
            return job.as_dict()

    def retry(self, job_id: str) -> str:
        """Re-queue a failed/cancelled/done job with the same function.

        Returns the (same) job id. The job goes back to "queued" with
        progress/error cleared.
        """
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise MediaEditError(f"unknown media job {job_id!r}")
            if job.status not in ("failed", "cancelled", "done"):
                raise MediaEditError(
                    f"can only retry a finished job, {job_id} is "
                    f"{job.status}")
            fn = getattr(job, "_fn", None)
            if fn is None:
                raise MediaEditError(
                    f"job {job_id} has no function to retry")
            job.status = "queued"
            job.progress = None
            job.error = ""
            job.result = {}
            job.output_ref = ""
            job.started_at = None
            job.finished_at = None
            if hasattr(job, "_cancel_requested"):
                delattr(job, "_cancel_requested")
            if hasattr(job, "_cancel_requested_at"):
                delattr(job, "_cancel_requested_at")
            self._record(job)
            self._queue.append(job_id)
            self._cond.notify_all()
            _log.info("media job %s retried", job_id)
            return job_id

    # -- worker -------------------------------------------------------------
    def _pick_locked(self) -> MediaJob | None:
        """Best eligible queued job.  Interactive jumps everything;
        background may not take the last worker (owner reserve) —
        unless it has aged past 60s, so it is never starved forever.
        Aging: every 10s waited promotes effective priority by 5."""
        now = time.time()
        best: MediaJob | None = None
        best_key: tuple[float, float] | None = None
        for job_id in self._queue:
            job = self._jobs[job_id]
            waited = max(0.0, now - job.created_at)
            if (job.priority == "background" and self.workers > 1
                    and self._running >= self.workers - 1
                    and waited < 60.0):
                continue  # keep one lane free for the owner
            effective = LANES[job.priority] - min(15.0, waited / 2.0)
            key = (effective, job.created_at)
            if best_key is None or key < best_key:
                best, best_key = job, key
        if best is not None:
            self._queue.remove(best.id)
        return best

    def _finish_locked(self, job: MediaJob, status: str) -> None:
        """Terminal transition (lock held): record, count, wake
        waiters, and teach the department under the true label."""
        job.status = status
        job.finished_at = time.time()
        self._counts[status] = self._counts.get(status, 0) + 1
        self._record(job)
        self._cond.notify_all()
        latency = ((job.finished_at - job.started_at) * 1000
                   if job.started_at else None)
        label = {"done": (True, None),
                 "failed": (False, "errored"),
                 "cancelled": (False, "stale")}[status]
        try:
            from .department import record_media_edit_outcome
            record_media_edit_outcome(
                f"job:{job.kind}", label[0],
                detail=job.error[:200] if status == "failed" else
                f"job {job.id} {status}",
                latency_ms=latency, status=label[1])
        except Exception:  # noqa: BLE001 - learning is fail-open
            pass

    def _run(self) -> None:
        while True:
            with self._cond:
                job = None
                while job is None:
                    job = self._pick_locked()
                    if job is None:
                        # Wake periodically so aging/reserve expiry
                        # is honoured even with no new submissions.
                        self._cond.wait(0.5 if self._queue else None)
                if getattr(job, "_cancel_requested", False):
                    self._finish_locked(job, "cancelled")
                    continue
                job.status = "running"
                job.started_at = time.time()
                self._running += 1
                if job.priority == "background":
                    self._running_background += 1
                self._record(job)
                self._cond.notify_all()

            def _progress(p: float, _job: MediaJob = job) -> None:
                if getattr(_job, "_cancel_requested", False):
                    raise _JobCancelled(f"job {_job.id} cancelled")
                self._set_progress(_job.id, p)

            fn = getattr(job, "_fn", None)
            try:
                assert fn is not None
                result = fn(_progress)
                with self._lock:
                    job.progress = 1.0
                    job.result = result or {}
                    out = (result or {}).get("output", "")
                    job.output_ref = (out if isinstance(out, str)
                                      else str(out))
                    self._finish_locked(job, "done")
                _log.info("media job %s done: %s", job.id,
                          job.output_ref)
            except _JobCancelled:
                _log.info("media job %s cancelled mid-run", job.id)
                with self._lock:
                    self._finish_locked(job, "cancelled")
            except Exception as exc:  # noqa: BLE001 - job failure is data
                _log.warning("media job %s failed: %s", job.id, exc)
                with self._lock:
                    job.error = str(exc)
                    self._finish_locked(job, "failed")
            finally:
                with self._lock:
                    self._running -= 1
                    if job.priority == "background":
                        self._running_background -= 1
                    self._cond.notify_all()

    def _set_progress(self, job_id: str, value: float) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None:
                job.progress = max(0.0, min(1.0, value))


# Module-level default manager used by the tool layer. Tests may build their
# own JobManager for isolation.
_default_manager: JobManager | None = None
_default_lock = threading.Lock()


def get_manager(db: Any = None) -> JobManager:
    """The process-wide default manager. Passing a ``db`` attaches
    the durable record store (first db wins) — the tool layer passes
    its context database so records land in the shared store the
    outcome steward reads."""
    global _default_manager
    with _default_lock:
        if _default_manager is None:
            _default_manager = JobManager(db=db)
        elif db is not None:
            _default_manager.attach_db(db)
        return _default_manager


def job_status(job_id: str) -> dict[str, Any]:
    return get_manager().status(job_id)
