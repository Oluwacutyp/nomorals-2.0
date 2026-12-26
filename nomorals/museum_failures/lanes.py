"""Museum failures pipeline lanes department.

Parallel aggregation lanes with per-key ordering and per-item
error isolation, sized by the owner (``0`` = unlimited lanes
sized to the work; capability is invariant, only width adapts).
Recording itself never queues here — it is O(1) on the caller's
lane plus the writer lane — so no Museum caller waits behind a
batch, and the owner lane is the caller's own thread.
"""

from __future__ import annotations

import os
from typing import Any, Callable, Iterable

from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

__all__ = ["parallel_map", "resolve_workers"]

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width: explicit > ``NM_MUSEUM_FAILURES_WORKERS`` > default.

    ``0``/negative from the owner means unlimited (sized to the
    work); the default is CPU-bounded.  Every entry is aggregated
    on every profile — only width adapts.
    """
    if workers is not None and (isinstance(workers, bool)
                                or not isinstance(workers, int)):
        raise TypeError("workers must be an int or None "
                        "(0 = owner unlimited)")
    if items is not None and (isinstance(items, bool)
                              or not isinstance(items, int)):
        raise TypeError("items must be an int or None")
    chosen = workers
    if chosen is None:
        raw = os.environ.get("NM_MUSEUM_FAILURES_WORKERS", "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        chosen = max(4, (os.cpu_count() or 4) * 2)
    elif chosen <= 0:
        chosen = max(items or 1, 1)
    if items is not None:
        chosen = min(chosen, max(1, items))
    return max(1, int(chosen))


def parallel_map(fn: Callable[[Any], Any], items: Iterable[Any], *,
                 workers: int | None = None,
                 capture_errors: bool = False,
                 owner: bool = False) -> list[Any]:
    """Run ``fn`` over ``items`` on parallel lanes, order preserved.

    Result *i* answers item *i* however lanes finish; with
    ``capture_errors`` a failing item yields an error slot instead
    of sinking the batch.  Recording itself never queues here —
    it is O(1) on the caller's lane plus the writer lane.
    """
    if not callable(fn):
        raise TypeError("fn must be callable")
    for _name, _val in (("capture_errors", capture_errors),
                        ("owner", owner)):
        if not isinstance(_val, bool):
            raise TypeError(f"{_name} must be a boolean")
    seq = list(items)
    if not seq:
        return []
    width = len(seq) if owner else resolve_workers(
        workers, items=len(seq))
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
                            thread_name_prefix="museum-failures-lane", work_kind="unknown") \
            as pool:
        futures = [pool.submit(fn, item) for item in seq]
        out = []
        for future in futures:
            try:
                out.append(future.result())
            except Exception as exc:  # noqa: BLE001
                if not capture_errors:
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out
