"""Archives pipeline department: parallel batch lanes.

Batch identify/info/list/hash/verify/extract/create work on
bounded thread lanes sized by the profile-aware runtime tune
with an owner override that is unlimited (``NM_ARCHIVES_WORKERS``;
``0`` = lanes sized to the work). Capability never shrinks with
the profile, only lane width adapts. Each batch owns its lanes,
so no caller — and never the owner-interactive lane — waits
behind another caller's batch. Results keep input order
(per-key ordering); one bad archive never sinks the batch.
Retry with capped exponential backoff covers transient IO.
"""

from __future__ import annotations

import os
import threading
import time
from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Iterable, Optional, Sequence

if TYPE_CHECKING:
    from .index import ArchiveIndex

from .learning import record_outcome, suppress_learning

__all__ = [
    "create_many", "detect_many", "extract_many", "info_many",
    "list_many", "parallel_map", "resolve_workers", "scan_archives",
    "sha256_many", "verify_many", "with_retry",
]

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width for parallel archive work.

    Precedence: explicit ``workers`` > ``NM_ARCHIVES_WORKERS`` owner
    override > runtime-tune sizing envelope (profile-aware) > CPU
    count. ``0``/negative from the owner means unlimited — sized to
    the work itself. Capability is invariant: every profile runs the
    same identify/hash/verify/extract; only width adapts.
    """
    if workers is not None and (isinstance(workers, bool)
                                 or not isinstance(workers, int)):
        raise ValueError(
            f"workers must be an int or None, got {workers!r}")
    if items is not None and (isinstance(items, bool)
                               or not isinstance(items, int)
                               or items < 0):
        raise ValueError(f"items must be a non-negative int, got {items!r}")
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get("NM_ARCHIVES_WORKERS") or "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        chosen = _tune_workers()
    if chosen is None or chosen <= 0:
        base = max(8, (os.cpu_count() or 4) * 4)
        chosen = max(base, items or 0)
    if items is not None:
        chosen = min(chosen, max(1, items))
    return max(1, int(chosen))


_tune_cache: dict[str, Any] = {"at": 0.0, "workers": None}


_tune_lock = threading.Lock()


def _tune_workers() -> int | None:
    """Profile-aware lane width from the runtime tune, cached 30 s."""
    now = time.monotonic()
    with _tune_lock:
        if _tune_cache["workers"] is not None \
                and now - _tune_cache["at"] < 30.0:
            return _tune_cache["workers"]
    try:
        from ..core.runtune import build_tune

        sizing = build_tune().sizing
        width = max(int(sizing.tool_batch_width),
                    int(sizing.background_width))
    except Exception:  # noqa: BLE001 — sizing is advisory
        return None
    with _tune_lock:
        _tune_cache.update(at=now, workers=width)
    return width


def parallel_map(fn: Callable[[Any], Any], items: Iterable[Any], *,
                 workers: int | None = None,
                 capture_errors: bool = False,
                 owner: bool = False) -> list[Any]:
    """Run ``fn`` over ``items`` on parallel lanes, order preserved.

    Per-key ordering: result *i* answers item *i* however the lanes
    finish. Each call owns its pool — backpressure is the lane
    width, and no batch ever queues behind another batch; an
    ``owner=True`` (owner-interactive lane) batch gets a lane per
    item immediately. With ``capture_errors`` a failing item yields
    ``{"ok": False, "error": ...}`` in its slot instead of sinking
    the batch (recovery); without it the first failure in input
    order raises, deterministically.
    """
    seq = list(items)
    if not seq:
        return []
    width = len(seq) if owner else resolve_workers(workers,
                                                    items=len(seq))
    if width == 1 or len(seq) == 1:
        out = []
        for item in seq:
            try:
                out.append(fn(item))
            except Exception as exc:  # noqa: BLE001
                if not capture_errors:
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out
    with ThreadPoolExecutor(max_workers=width,
                            thread_name_prefix="archives-lane", work_kind="unknown") as pool:
        futures = [pool.submit(fn, item) for item in seq]
        out = []
        for fut in futures:  # input order, never completion order
            try:
                out.append(fut.result())
            except Exception as exc:  # noqa: BLE001
                if not capture_errors:
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out


def with_retry(fn: Callable[[], Any], *, attempts: int = 3,
               backoff_s: float = 0.05, max_backoff_s: float = 30.0,
               retry_on: tuple[type[BaseException], ...] = (OSError,),
               ) -> Any:
    """Retry transient IO with capped exponential backoff (recovery).

    ``attempts`` is owner-tunable and unlimited in spirit (0/negative
    means keep trying until success — the owner's call, stated, not
    a silent infinite loop: the default is a finite 3). Backoff is
    capped at ``max_backoff_s`` (0 = no cap, owner choice) so an
    unlimited retry never sleeps for hours between attempts.
    """
    if isinstance(attempts, bool) or not isinstance(attempts, int):
        raise ValueError(f"attempts must be an int, got {attempts!r}")
    if backoff_s < 0 or max_backoff_s < 0:
        raise ValueError("backoff values must be >= 0")
    attempt = 0
    while True:
        attempt += 1
        try:
            return fn()
        except retry_on:
            if attempts > 0 and attempt >= attempts:
                raise
            delay = backoff_s * (2 ** min(attempt - 1, 30))
            if max_backoff_s > 0:
                delay = min(delay, max_backoff_s)
            time.sleep(delay)


def _batch(action: str, results: list[Any], started: float,
           workers: int) -> dict[str, Any]:
    failed = sum(1 for r in results
                 if isinstance(r, dict) and r.get("ok") is False)
    elapsed = time.perf_counter() - started
    record_outcome(action, failed == 0,
                   detail=f"{len(results)} items, {failed} failed",
                   latency_ms=elapsed * 1000)
    return {"action": action, "count": len(results),
            "ok_count": len(results) - failed, "failed": failed,
            "results": results, "workers": workers,
            "elapsed_s": round(elapsed, 4)}


def _run_batch(action: str, fn: Callable[[Any], Any],
               items: Sequence[Any], workers: int | None,
               owner: bool) -> dict[str, Any]:
    seq = list(items)
    started = time.perf_counter()
    width = len(seq) if owner and seq else resolve_workers(
        workers, items=len(seq) or None)
    with suppress_learning():
        results = parallel_map(fn, seq, workers=workers, owner=owner,
                               capture_errors=True)
    return _batch(action, results, started, width)


def detect_many(paths: Iterable[str | Path], *,
                workers: int | None = None,
                owner: bool = False) -> dict[str, Any]:
    """Identify many files by magic bytes, in parallel."""
    from .identify import detect_format

    return _run_batch(
        "detect_many",
        lambda p: {"path": str(p), "format": detect_format(p),
                   "ok": True},
        list(paths), workers, owner)


def info_many(context: Any, paths: Iterable[str], *,
              workers: int | None = None,
              owner: bool = False) -> dict[str, Any]:
    """Archivist.info over many workspace paths, in parallel."""
    from .core import Archivist

    def one(path: str) -> dict[str, Any]:
        info = Archivist(context).info(path)
        return {**info, "ok": not str(
            info.get("note") or "").startswith("unreadable")}

    return _run_batch("info_many", one, list(paths), workers, owner)


def list_many(context: Any, paths: Iterable[str], *,
              workers: int | None = None,
              owner: bool = False) -> dict[str, Any]:
    """Archivist.list over many workspace paths, in parallel."""
    from .core import Archivist

    def one(path: str) -> dict[str, Any]:
        out = Archivist(context).list(path)
        note = str(out.get("note") or "")
        return {**out, "ok": not note.startswith("unreadable")}

    return _run_batch("list_many", one, list(paths), workers, owner)


def sha256_many(paths: Iterable[str | Path], *,
                workers: int | None = None,
                owner: bool = False) -> dict[str, Any]:
    """Streaming SHA-256 over many files, in parallel lanes."""
    from .digest import sha256_file

    return _run_batch(
        "sha256_many",
        lambda p: {"path": str(p), "sha256": sha256_file(p),
                   "ok": True},
        list(paths), workers, owner)


def verify_many(paths: Iterable[str | Path], *,
                workers: int | None = None,
                owner: bool = False) -> dict[str, Any]:
    """verify_bundle over many bundles, in parallel (member hashing
    inside each bundle is parallel too — see core.verify_bundle)."""
    from .bundle import verify_bundle

    return _run_batch(
        "verify_many",
        lambda p: {**verify_bundle(p)},
        list(paths), workers, owner)


def extract_many(context: Any,
                 jobs: Iterable[tuple[str, str] | dict[str, Any]], *,
                 workers: int | None = None,
                 owner: bool = False) -> dict[str, Any]:
    """Extract many archives (each to its own dest), in parallel.

    Per-key ordering: each job's dest is its own, so lanes never
    contend on one tree; a partial extraction is a failed item
    under its true label, never a silent success.
    """
    from .core import Archivist

    def one(job: Any) -> dict[str, Any]:
        if isinstance(job, dict):
            path, dest = job["path"], job.get("dest", "")
            password = job.get("password")
        else:
            path, dest = job
            password = None
        out = Archivist(context).extract(path, dest=dest,
                                         password=password)
        return {**out, "ok": bool(out.get("extracted"))
                and not out.get("skipped_count")}

    return _run_batch("extract_many", one, list(jobs), workers, owner)


def create_many(context: Any, jobs: Iterable[dict[str, Any]], *,
                workers: int | None = None,
                owner: bool = False) -> dict[str, Any]:
    """Create many archives ({paths, dest, fmt}) in parallel."""
    from .core import Archivist

    def one(job: dict[str, Any]) -> dict[str, Any]:
        out = Archivist(context).create(
            list(job["paths"]), job["dest"],
            fmt=job.get("fmt", "zip"),
            arc_base=job.get("arc_base", ""),
            password=job.get("password"))
        return {**out, "ok": True}

    return _run_batch("create_many", one, list(jobs), workers, owner)


_ARCHIVE_SUFFIXES = (".zip", ".tar", ".tar.gz", ".tgz", ".tar.bz2",
                     ".tbz2", ".tar.xz", ".txz", ".gz", ".bz2", ".xz",
                     ".7z", ".rar", ".zst")


def scan_archives(root: str | Path, *,
                  index: ArchiveIndex | None = None,
                  workers: int | None = None, owner: bool = False,
                  extensions_only: bool = False) -> dict[str, Any]:
    """Find every archive under ``root`` and (re)index it.

    Default identification is by magic bytes over every file — a
    renamed archive is still an archive (universal, no extension
    gate). ``extensions_only`` is the owner's fast path for huge
    trees. Detection and indexing both run on parallel lanes.
    """
    base = Path(root)
    started = time.perf_counter()
    if not base.is_dir():
        record_outcome("scan_archives", False,
                       detail=f"root is not a directory: {base}")
        return {"root": str(base), "ok": False,
                "error": f"root is not a directory: {base}",
                "files_seen": 0, "archives_found": 0,
                "by_format": {}, "index": None,
                "elapsed_s": round(time.perf_counter() - started, 4)}
    files = sorted(f for f in base.rglob("*") if f.is_file())
    if extensions_only:
        files = [f for f in files
                 if f.name.lower().endswith(_ARCHIVE_SUFFIXES)]
    with suppress_learning():
        detected = detect_many(files, workers=workers, owner=owner)
    archives = [Path(r["path"]) for r in detected["results"]
                if r.get("format") not in (None, "unknown")]
    by_format: dict[str, int] = {}
    for r in detected["results"]:
        fmt = r.get("format")
        if fmt not in (None, "unknown"):
            by_format[fmt] = by_format.get(fmt, 0) + 1
    if index is not None:
        idx = index
    else:
        from .index import ArchiveIndex

        idx = ArchiveIndex()
    refreshed = idx.refresh(archives, workers=workers, owner=owner)
    record_outcome(
        "scan_archives", True,
        detail=f"{len(archives)} archives in {len(files)} files",
        latency_ms=(time.perf_counter() - started) * 1000)
    return {"root": str(base), "ok": True, "files_seen": len(files),
            "archives_found": len(archives),
            "by_format": by_format,
            "index": refreshed,
            "elapsed_s": round(time.perf_counter() - started, 4)}
