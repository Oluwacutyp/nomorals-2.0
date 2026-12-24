"""Free-disk measurement shared by the update preflight, the
doctor, and the housekeeping disk watch.

Lives in core (stdlib only) so every layer above — the updater,
the partner runtime, the CLI doctor — measures with the same
stick without an upward import.

The 2026-11-08 EC2 incident: the owner's /update failed at its
snapshot step — "database or disk is full" — because pre-update
snapshots had accumulated with no retention bound and nothing
anywhere measured the disk. The update discovered the full disk
by failing into it, mid-transaction.

These helpers are the ONE measuring stick every surface shares,
so the preflight's "needs", the doctor's floor, and the
housekeeping warning can never drift apart:

* one update needs room for the pre-update snapshot it is about
  to take — the database file, its WAL sidecar, and the blob
  store the snapshot copies wholesale;
* plus an EQUAL amount of headroom for the pull/checkout churn
  of the update itself.  ``need = 2 x snapshot`` everywhere.

Wave 49 (2026-12-24, the 602 s group-actor stall): measuring
must never BE the outage.  ``disk_report`` used to walk the home
tree four-plus times (blob store, snapshot store, every top
area, media caches — each a full ``os.walk``), unbounded, and
the housekeeping beat ran it synchronously on the message path.
On the owner's RDP home that blocked a group actor for 602 s.
Now:

* one single ``os.scandir`` pass over home computes areas,
  snapshot-store and media-cache totals together (the blob
  store, when it lives under home, is subtotalled in the same
  pass — no repeat walks);
* every walk is BOUNDED by an entry cap and a time budget
  (``max_entries`` / ``time_budget_s``; <= 0 means explicitly
  unbounded, for a doctor run that wants the full truth);
* a walk that hits its budget stops and the report is labelled
  ``partial`` (with the reason and how much was scanned) —
  sizes are then honest lower bounds, never silently exact;
* walk-derived numbers are cached for a short TTL
  (``cache_ttl_s``); ``free_bytes`` is always measured fresh
  (it is one syscall), so a cached report can never hide a
  disk that filled since.
"""

from __future__ import annotations

import os
import shutil
import threading
import time
from pathlib import Path
from typing import Any

__all__ = [
    "disk_report",
    "evict_cache_dir",
    "free_bytes",
    "home_areas",
    "human_bytes",
    "largest_area_note",
    "media_cache_stats",
    "snapshot_bytes_estimate",
    "snapshot_store_stats",
    "update_need_bytes",
]

#: Default walk bounds.  Generous enough that a normal install
#: measures exactly; small enough that a pathological home
#: (the RDP tree behind the 602 s stall) stops in seconds and
#: reports partial instead of eating the message path.
_DEFAULT_MAX_ENTRIES = 250_000
_DEFAULT_TIME_BUDGET_S = 30.0
_DEFAULT_CACHE_TTL_S = 120.0


def _resolve_budget(max_entries: int | None,
                    time_budget_s: float | None,
                    ) -> tuple[int, float]:
    """(entry cap, seconds budget); <= 0 = unbounded.  ``None``
    takes the env override or the module default."""
    if max_entries is None:
        try:
            max_entries = int(os.environ.get(
                "NM_DISK_WALK_MAX_ENTRIES", "") or
                _DEFAULT_MAX_ENTRIES)
        except ValueError:
            max_entries = _DEFAULT_MAX_ENTRIES
    if time_budget_s is None:
        try:
            time_budget_s = float(os.environ.get(
                "NM_DISK_WALK_TIME_BUDGET_S", "") or
                _DEFAULT_TIME_BUDGET_S)
        except ValueError:
            time_budget_s = _DEFAULT_TIME_BUDGET_S
    return int(max_entries), float(time_budget_s)


class _WalkBudget:
    """Cooperative bound for one walk: entry cap + deadline.
    Checked in batches so the check itself stays cheap."""

    __slots__ = ("max_entries", "deadline", "entries", "partial",
                 "reason", "_since_check")

    def __init__(self, max_entries: int, time_budget_s: float):
        self.max_entries = int(max_entries)
        self.deadline = (time.monotonic() + float(time_budget_s)
                         if time_budget_s and time_budget_s > 0
                         else None)
        self.entries = 0
        self.partial = False
        self.reason = ""
        self._since_check = 0

    def tick(self) -> bool:
        """Count one entry; False when the budget is spent."""
        self.entries += 1
        if self.max_entries > 0 and self.entries > self.max_entries:
            self.partial = True
            self.reason = (f"entry cap {self.max_entries} reached")
            return False
        self._since_check += 1
        if self.deadline is not None and self._since_check >= 256:
            self._since_check = 0
            if time.monotonic() >= self.deadline:
                self.partial = True
                self.reason = "time budget reached"
                return False
        return True


def human_bytes(n: int) -> str:
    """Same rendering as the snapshot list (os/snapshots)."""
    units = ["B", "KB", "MB", "GB", "TB"]
    value = float(max(0, int(n)))
    for unit in units:
        if value < 1024 or unit == units[-1]:
            return f"{value:.1f}{unit}" if unit != "B" else f"{int(value)}B"
        value /= 1024
    return f"{value:.1f}TB"  # pragma: no cover - unreachable


def _existing_anchor(path: Path) -> Path:
    """The nearest existing ancestor of ``path`` (disk_usage needs
    a path that exists; a fresh install's home may not yet)."""
    p = Path(path)
    while not p.exists() and p.parent != p:
        p = p.parent
    return p


def free_bytes(path: str | os.PathLike[str]) -> int:
    """Free bytes on the volume holding ``path``.  One syscall —
    always safe on a hot path, never cached."""
    return int(shutil.disk_usage(_existing_anchor(Path(path))).free)


def _file_size(path: Path) -> int:
    try:
        return int(path.stat().st_size)
    except OSError:
        return 0


def _entry_size(entry: os.DirEntry) -> int | None:
    """File size for a scandir entry, or None when the entry is
    a directory to descend into.  Symlinks to directories are
    neither descended nor counted (the old os.walk semantics);
    symlinks to files count at their target's size."""
    try:
        if entry.is_dir(follow_symlinks=False):
            return None
        if entry.is_symlink() and entry.is_dir(follow_symlinks=True):
            return -1  # dir symlink: skip entirely
        return int(entry.stat(follow_symlinks=True).st_size)
    except OSError:
        return 0


def _bounded_dir_size(root: Path, budget: _WalkBudget) -> int:
    """Size of one tree via iterative scandir, budget-bounded.
    On budget exhaustion returns the lower bound scanned so far
    and marks ``budget.partial``."""
    total = 0
    stack: list[str] = [str(root)]
    while stack:
        if budget.partial:
            break
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    if not budget.tick():
                        return total
                    size = _entry_size(entry)
                    if size is None:
                        stack.append(entry.path)
                    elif size > 0:
                        total += size
        except OSError:
            continue
    return total


def _dir_size(root: Path) -> int:
    """Unbounded size (kept for internal callers that explicitly
    want the full walk; new code passes a budget)."""
    return _bounded_dir_size(root, _WalkBudget(0, 0.0))


def snapshot_bytes_estimate(db_path: str | os.PathLike[str],
                            blob_dir: str | os.PathLike[str] | None = None,
                            *, max_entries: int | None = None,
                            time_budget_s: float | None = None,
                            ) -> int:
    """What one snapshot of the current state will occupy: the
    database file + its WAL/SHM sidecars + the blob store (a
    snapshot copies all three).  The blob walk is bounded; on a
    partial walk this is a lower bound (``disk_report`` labels
    that case — this bare-int form cannot)."""
    db = Path(db_path)
    total = (_file_size(db)
             + _file_size(Path(str(db) + "-wal"))
             + _file_size(Path(str(db) + "-shm")))
    if blob_dir:
        blob = Path(blob_dir)
        if blob.is_dir():
            cap, secs = _resolve_budget(max_entries, time_budget_s)
            total += _bounded_dir_size(blob, _WalkBudget(cap, secs))
    return total


def update_need_bytes(db_path: str | os.PathLike[str],
                      blob_dir: str | os.PathLike[str] | None = None,
                      *, max_entries: int | None = None,
                      time_budget_s: float | None = None,
                      ) -> int:
    """What one update needs free: its pre-update snapshot plus
    an equal headroom for the pull/checkout churn."""
    return 2 * snapshot_bytes_estimate(
        db_path, blob_dir, max_entries=max_entries,
        time_budget_s=time_budget_s)


def _scan_home(home: Path, budget: _WalkBudget,
               blob_rel: tuple[str, ...] | None = None,
               ) -> dict[str, Any]:
    """ONE scandir pass over ``home`` computing everything the
    report needs: per-top-area bytes, snapshot-store count/bytes,
    WhatsApp media-cache dirs/bytes, and (when the blob store
    lives under home) the blob subtotal.  Replaces the four
    separate full walks the old report did."""
    areas: dict[str, int] = {}
    area_partial: set[str] = set()
    store_count = 0
    store_bytes = 0
    cache_dirs: set[str] = set()
    cache_bytes = 0
    blob_bytes = 0
    # stack items: (path, relative parts tuple)
    stack: list[tuple[str, tuple[str, ...]]] = [(str(home), ())]
    while stack:
        if budget.partial:
            break
        current, rel = stack.pop()
        try:
            entries = os.scandir(current)
        except OSError:
            continue
        # Streamed, never materialised: one directory with a
        # million entries must hit the budget during listing,
        # not after building the list.
        for entry in entries:
            if not budget.tick():
                if rel:
                    area_partial.add(rel[0])
                break
            child_rel = rel + (entry.name,)
            size = _entry_size(entry)
            if size is None:
                # A directory.  Register the structural facts the
                # old per-purpose walks derived from directory
                # names alone.
                if len(child_rel) == 1:
                    areas.setdefault(child_rel[0], 0)
                if len(child_rel) == 2 and child_rel[0] == "snapshots":
                    store_count += 1
                if _is_media_cache_rel(child_rel):
                    cache_dirs.add(entry.path)
                stack.append((entry.path, child_rel))
                continue
            if size <= 0:
                continue
            if len(child_rel) >= 2:
                areas[child_rel[0]] = areas.get(child_rel[0], 0) + size
            # Snapshot store bytes: files under snapshots/<child>/…
            # (files directly under snapshots/ were never counted
            # in store_bytes by the old walk — preserved).
            if len(child_rel) >= 3 and child_rel[0] == "snapshots":
                store_bytes += size
            if _under_media_cache(child_rel):
                cache_bytes += size
            if blob_rel is not None and child_rel[:len(blob_rel)] \
                    == blob_rel and len(child_rel) > len(blob_rel):
                blob_bytes += size
    area_list = [{"name": name, "bytes": total,
                  **({"partial": True} if name in area_partial
                     or budget.partial else {})}
                 for name, total in areas.items()]
    area_list.sort(key=lambda a: -int(a["bytes"]))
    return {
        "areas": area_list,
        "store_count": store_count,
        "store_bytes": store_bytes,
        "media_cache_dirs": sorted(cache_dirs),
        "media_cache_bytes": cache_bytes,
        "blob_bytes": blob_bytes,
    }


def _is_media_cache_rel(rel: tuple[str, ...]) -> bool:
    """``<area>/data/whatsapp_sessions/wa-<n>-media`` or the
    direct ``data/whatsapp_sessions/wa-<n>-media`` (workspace IS
    home) — the pairing supervisor's layout."""
    if not rel[-1].endswith("-media"):
        return False
    if len(rel) == 3:
        return rel[0] == "data" and rel[1] == "whatsapp_sessions"
    if len(rel) == 4:
        return rel[1] == "data" and rel[2] == "whatsapp_sessions"
    return False


def _under_media_cache(rel: tuple[str, ...]) -> bool:
    # File under a media-cache dir: some ancestor prefix of the
    # file's rel path is a media-cache dir.
    for cut in (3, 4):
        if len(rel) > cut and _is_media_cache_rel(rel[:cut]):
            return True
    return False


def snapshot_store_stats(home: str | os.PathLike[str],
                         *, max_entries: int | None = None,
                         time_budget_s: float | None = None,
                         ) -> tuple[int, int]:
    """(count, total bytes) of the snapshot store under ``home``."""
    root = Path(home) / "snapshots"
    count = 0
    total = 0
    if root.is_dir():
        cap, secs = _resolve_budget(max_entries, time_budget_s)
        budget = _WalkBudget(cap, secs)
        try:
            with os.scandir(root) as it:
                children = list(it)
        except OSError:
            children = []
        for child in children:
            try:
                if not child.is_dir(follow_symlinks=False):
                    continue
            except OSError:
                continue
            count += 1
            total += _bounded_dir_size(Path(child.path), budget)
            if budget.partial:
                break
    return count, total


def home_areas(home: str | os.PathLike[str],
               *, max_entries: int | None = None,
               time_budget_s: float | None = None,
               ) -> list[dict[str, Any]]:
    """Size of every top-level area under ``home``, largest first:
    ``[{"name": "workspace", "bytes": N}, ...]``.  The whole-tree
    accounting the 2026-11-08 incident proved necessary: the pile
    that filled the disk was NOT the snapshot store this module
    was built around — it was a WhatsApp download cache three
    levels down inside ``workspace/``, invisible to every number
    the doctor and the preflight used to print.  An area list
    makes the biggest writer a measured fact, not a discovery
    made by failing into a full disk.  Bounded (wave 49): an
    area cut short by the budget carries ``partial: True``."""
    root = Path(home)
    if not root.is_dir():
        return []
    cap, secs = _resolve_budget(max_entries, time_budget_s)
    return _scan_home(root, _WalkBudget(cap, secs))["areas"]


def media_cache_stats(home: str | os.PathLike[str],
                      *, max_entries: int | None = None,
                      time_budget_s: float | None = None,
                      ) -> tuple[list[str], int]:
    """(dirs, total bytes) of the WhatsApp bridges' inbound-media
    download caches under ``home``.  The layout is the pairing
    supervisor's: sessions live at ``<workspace>/data/
    whatsapp_sessions/wa-<number>`` and each account's download
    cache is the sibling ``wa-<number>-media`` directory.  The
    workspace's own name is configurable, so the sessions root is
    found one level down from any top-level area (and directly
    under home when the workspace IS home)."""
    root = Path(home)
    if not root.is_dir():
        return [], 0
    cap, secs = _resolve_budget(max_entries, time_budget_s)
    scan = _scan_home(root, _WalkBudget(cap, secs))
    return scan["media_cache_dirs"], scan["media_cache_bytes"]


def evict_cache_dir(root: str | os.PathLike[str], *,
                    cap_bytes: int,
                    min_age_seconds: float = 0.0,
                    now: float | None = None,
                    max_entries: int | None = None,
                    time_budget_s: float | None = None,
                    ) -> dict[str, Any]:
    """Bound one cache directory to ``cap_bytes``, oldest first.

    ``cap_bytes`` 0 (or negative) means unlimited: nothing is
    evicted (slice 27 — without this the sweep below would evict
    until ``total <= 0``, i.e. every file in the directory).

    Files younger than ``min_age_seconds`` are evicted only when
    the older files alone cannot bring the total under the cap —
    the cap is HARD (a cache that outruns its grace window in an
    hour still stops at the cap), the grace only decides the
    order within one sweep.  A file that cannot be removed is
    counted in ``errors`` and left in place — never silently
    swallowed, and the sweep carries on with the next victim.
    Returns the run's ledger: files/bytes evicted, what remains,
    and the error count.

    Wave 49: the listing walk is bounded (entry cap + time
    budget, scandir).  A partial listing evicts from what was
    seen when the seen total alone exceeds the cap — progress
    every beat, labelled ``partial`` — and never evicts on a
    partial listing that looks under-cap (the unseen remainder
    is unknown, not zero)."""
    root_path = Path(root)
    # Ledger shape is a pinned contract (mediacache discipline
    # tests compare it exactly): partial/entries_scanned keys
    # appear only on a budget-cut listing, where they label it.
    result: dict[str, Any] = {"files_evicted": 0, "bytes_freed": 0,
                              "bytes_remaining": 0, "errors": 0}
    if not root_path.is_dir():
        return result
    stamp = time.time() if now is None else float(now)
    cap_entries, secs = _resolve_budget(max_entries, time_budget_s)
    budget = _WalkBudget(cap_entries, secs)
    files: list[tuple[float, int, Path]] = []
    total = 0
    stack: list[str] = [str(root_path)]
    while stack and not budget.partial:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    if not budget.tick():
                        break
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                            continue
                        if entry.is_symlink() and entry.is_dir(
                                follow_symlinks=True):
                            continue
                        st = entry.stat(follow_symlinks=True)
                    except OSError:
                        result["errors"] += 1
                        continue
                    files.append((float(st.st_mtime),
                                  int(st.st_size), Path(entry.path)))
                    total += int(st.st_size)
        except OSError:
            result["errors"] += 1
            continue
    if budget.partial:
        result["partial"] = True
        result["entries_scanned"] = budget.entries
    result["bytes_remaining"] = total
    if int(cap_bytes) <= 0:
        # 0 = unlimited: no cap, nothing to evict.
        return result
    if total <= int(cap_bytes):
        return result
    files.sort(key=lambda f: f[0])
    grace = float(min_age_seconds or 0.0)
    ordered = [f for f in files if stamp - f[0] >= grace] \
        + [f for f in files if stamp - f[0] < grace]
    for _mtime, size, p in ordered:
        if total <= int(cap_bytes):
            break
        try:
            p.unlink()
        except OSError:
            result["errors"] += 1
            continue
        total -= size
        result["files_evicted"] += 1
        result["bytes_freed"] += size
    result["bytes_remaining"] = total
    return result


# ── report cache (walk-derived numbers only; free is fresh) ─────
_REPORT_CACHE: dict[tuple, tuple[float, dict[str, Any]]] = {}
_REPORT_CACHE_LOCK = threading.Lock()


def _blob_rel(home: Path,
              blob_dir: str | os.PathLike[str] | None,
              ) -> tuple[str, ...] | None:
    if not blob_dir:
        return None
    try:
        rel = Path(blob_dir).resolve().relative_to(home.resolve())
    except (ValueError, OSError):
        return None
    return rel.parts


def disk_report(home: str | os.PathLike[str],
                db_path: str | os.PathLike[str],
                blob_dir: str | os.PathLike[str] | None = None,
                *, max_entries: int | None = None,
                time_budget_s: float | None = None,
                cache_ttl_s: float | None = None,
                ) -> dict[str, Any]:
    """The shared disk verdict: free space on the install volume
    (measured at ``home`` — the snapshot the update takes lands
    there), what one snapshot costs, what one update needs, the
    snapshot store's footprint, whether the volume is low
    (free < one update's need) — and the whole home tree's area
    accounting (``areas``, ``largest_area``, the WhatsApp media
    caches' footprint), so the biggest writer is named by the
    same report that judges the free space.

    Wave 49 bounds: ONE bounded scandir pass (see module
    docstring); walk-derived numbers cached ``cache_ttl_s``
    (default 120 s, 0 disables); ``free_bytes`` and the db/WAL
    sizes are always fresh.  ``partial: True`` means the walk
    hit its budget — every size is a lower bound and ``low``
    is certain only when True (``low_uncertain`` flags the
    partial-and-not-low case).  Pass ``max_entries=0,
    time_budget_s=0`` for an explicitly unbounded doctor-grade
    measure."""
    home_path = Path(home)
    cap, secs = _resolve_budget(max_entries, time_budget_s)
    ttl = _DEFAULT_CACHE_TTL_S if cache_ttl_s is None \
        else float(cache_ttl_s)
    key = (str(home_path), str(db_path), str(blob_dir or ""),
           cap, secs)
    walk: dict[str, Any] | None = None
    cached = False
    if ttl > 0:
        with _REPORT_CACHE_LOCK:
            hit = _REPORT_CACHE.get(key)
            if hit is not None and \
                    time.monotonic() - hit[0] < ttl:
                walk = hit[1]
                cached = True
    if walk is None:
        budget = _WalkBudget(cap, secs)
        blob_rel = _blob_rel(home_path, blob_dir)
        if home_path.is_dir():
            scan = _scan_home(home_path, budget, blob_rel)
        else:
            scan = {"areas": [], "store_count": 0, "store_bytes": 0,
                    "media_cache_dirs": [], "media_cache_bytes": 0,
                    "blob_bytes": 0}
        blob_bytes = int(scan["blob_bytes"])
        if blob_dir and blob_rel is None:
            blob = Path(blob_dir)
            if blob.is_dir():
                blob_bytes = _bounded_dir_size(blob, budget)
        walk = {
            "blob_bytes": blob_bytes,
            "store_count": scan["store_count"],
            "store_bytes": scan["store_bytes"],
            "areas": scan["areas"],
            "media_cache_bytes": scan["media_cache_bytes"],
            "media_cache_dirs": scan["media_cache_dirs"],
            "partial": budget.partial,
            "partial_reason": budget.reason,
            "entries_scanned": budget.entries,
        }
        if ttl > 0:
            with _REPORT_CACHE_LOCK:
                if len(_REPORT_CACHE) >= 32:
                    _REPORT_CACHE.clear()
                _REPORT_CACHE[key] = (time.monotonic(), walk)
    db = Path(db_path)
    snap = (_file_size(db)
            + _file_size(Path(str(db) + "-wal"))
            + _file_size(Path(str(db) + "-shm"))
            + int(walk["blob_bytes"]))
    need = 2 * snap
    free = free_bytes(home_path)
    areas = [dict(a) for a in walk["areas"]]
    partial = bool(walk["partial"])
    return {
        "free_bytes": free,
        "snapshot_bytes": snap,
        "need_bytes": need,
        "store_count": walk["store_count"],
        "store_bytes": walk["store_bytes"],
        "low": free < need,
        "low_uncertain": bool(partial and free >= need),
        "areas": areas,
        "largest_area": areas[0] if areas else None,
        "media_cache_bytes": walk["media_cache_bytes"],
        "media_cache_dirs": list(walk["media_cache_dirs"]),
        "partial": partial,
        "partial_reason": walk["partial_reason"],
        "entries_scanned": walk["entries_scanned"],
        "cached": cached,
    }


def largest_area_note(rep: dict[str, Any]) -> str:
    """The clause every disk surface appends when the home tree's
    biggest area outweighs the snapshot the update is about to
    take: the pile an update will trip over is named, with its
    size, instead of the report discussing only the snapshot
    store while a cache three levels down eats the volume.
    Empty when no area exceeds the snapshot estimate."""
    largest = rep.get("largest_area") or None
    if not largest:
        return ""
    if int(largest.get("bytes") or 0) <= int(
            rep.get("snapshot_bytes") or 0):
        return ""
    note = (f"biggest area: {largest.get('name')} "
            f"{human_bytes(int(largest.get('bytes') or 0))}")
    if largest.get("partial") or rep.get("partial"):
        note += " (partial scan — lower bound)"
    cache = int(rep.get("media_cache_bytes") or 0)
    if cache > 0:
        note += f" (whatsapp media cache {human_bytes(cache)})"
    return note
