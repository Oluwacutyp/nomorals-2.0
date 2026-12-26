"""The files department as a complete corporation.

The file class (``file.py`` / ``kinds.py`` / ``store.py`` /
``packs.py`` / ``exhibit.py`` / ``chat.py`` / ``tools.py``) already
covers the domain verbs. This organ is the corporation around them —
the departments a Hollywood/Google/Apple-grade operation has around
its specialists, composed into the one system, never a parallel
truth:

- **Specialists registry** — every sub-department, its module and
  its responsibility, declared in one place (:data:`SPECIALISTS`).
- **Pipeline lanes** — parallel scan/hash/index/search work runs on
  bounded thread lanes sized by the profile-aware runtime tune
  (``core.runtune`` sizing envelope) with an owner override that is
  unlimited; capability never shrinks with the profile, only lane
  width adapts. Results keep input order (per-key ordering), one
  bad item never sinks the batch, and no caller waits behind a
  serial queue.
- **Metrics / observability** — per-action counters, latencies and
  failure counts, plus a health/status surface.
- **Recovery** — corrupt index quarantine + rebuild lives in the
  store; this organ reports it and never lets a metrics/learning
  failure break file work (fail-open).
- **Learning / evolution** — every outcome, success AND failure,
  records into the shared department-learning contract
  (``core.department_learning.record_outcome``) under its true
  label, lazily and optionally: if the shared organ is absent the
  local ledger still counts, and file work never blocks on it.
- **QA + standalone proof** — :func:`qa_self_check` and
  ``python -m nomorals.files`` (demo / doctor / health / json)
  prove the department operable alone, including a parallel
  hash/index speed proof against the serial path on the same bytes.

Owner sovereignty: ``NM_FILES_WORKERS`` (or an explicit ``workers=``)
overrides lane width without limit; ``0`` means unlimited lanes
sized to the work. Nothing here gates, filters or refuses the
owner's files.
"""

from __future__ import annotations

import argparse
import contextlib
import contextvars
import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

__all__ = [
    "DEPARTMENT",
    "SPECIALISTS",
    "files_health",
    "learning_stats",
    "main",
    "metrics",
    "parallel_map",
    "qa_self_check",
    "record_outcome",
    "resolve_workers",
    "self_proof",
    "suppress_learning",
]

DEPARTMENT = "files"
_log = logging.getLogger(__name__)

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "identity": {"module": "nomorals.files.file",
                 "responsibility": "File identity, refs, hashing, cards"},
    "taxonomy": {"module": "nomorals.files.kinds",
                 "responsibility": "open kind/shelf taxonomy, magic sniff"},
    "store": {"module": "nomorals.files.store",
              "responsibility": "shelves, intake, durable index, "
                                "parallel scan/hash/search/dedupe/verify"},
    "packs": {"module": "nomorals.files.packs",
              "responsibility": "manifest artifact packs, verified unpack"},
    "exhibit": {"module": "nomorals.files.exhibit",
                "responsibility": "Museum census exhibitor"},
    "control": {"module": "nomorals.files.chat",
                "responsibility": "one dispatcher for chat/tool/CLI"},
    "tool": {"module": "nomorals.files.tools",
             "responsibility": "brain tool surface"},
    "parity_query": {"module": "nomorals.files.query",
                    "responsibility": "one validated parity surface: catalog "
                                      "counts create nothing, refs/writes "
                                      "tenant+owner scoped, corrupt/symlinked "
                                      "index refused, never emptied"},
    "corporation": {"module": "nomorals.files.department",
                    "responsibility": "lanes, metrics, health, learning, "
                                      "QA, standalone proof"},
}

# ---------------------------------------------------------------------------
# Metrics + learning ledger (local truth + shared contract, fail-open)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "files_learning_suppressed", default=0)


@contextlib.contextmanager
def suppress_learning():
    """Inner calls don't double-record; the outer surface records once."""
    token = _suppressed.set(_suppressed.get() + 1)
    try:
        yield
    finally:
        _suppressed.reset(token)


def _count(action: str, success: bool, latency_ms: float | None) -> None:
    with _lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0,
            "latency_ms_total": 0.0, "latency_ms_max": 0.0,
            "last_error": ""})
        row["calls"] += 1
        row["success" if success else "failure"] += 1
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one files outcome: local metrics + shared learning.

    Success AND failure both teach, under their true label (a
    blocked route passes ``status="denied"`` and is never counted
    as incompetence or success). Lazy optional import of the shared
    contract; fail-open — learning never breaks file work.
    """
    if not isinstance(action, str) or not action.strip():
        raise ValueError("action must be a non-empty string")
    if not isinstance(success, bool):
        raise ValueError("success must be a boolean")
    _count(action, success, latency_ms)
    if _suppressed.get():
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "suppressed": True}
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared(DEPARTMENT, action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("files learning record unavailable: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}


def metrics() -> dict[str, Any]:
    """Per-action counters with mean/max latency (observability)."""
    with _lock:
        actions = {name: dict(row) for name, row in _metrics.items()}
    for row in actions.values():
        calls = row["calls"] or 1
        row["latency_ms_mean"] = round(row["latency_ms_total"] / calls, 3)
        row["latency_ms_total"] = round(row["latency_ms_total"], 3)
        row["latency_ms_max"] = round(row["latency_ms_max"], 3)
    return {"department": DEPARTMENT, "actions": actions,
            "calls": sum(r["calls"] for r in actions.values()),
            "failures": sum(r["failure"] for r in actions.values())}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + the local ledger."""
    shared: dict[str, Any] = {}
    try:
        from ..core.department_learning import department_learning_stats

        shared = department_learning_stats(DEPARTMENT)
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "local": metrics()}


# ---------------------------------------------------------------------------
# Pipeline lanes: profile-aware sizing, owner override, no serial queue
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width for parallel file work.

    Precedence: explicit ``workers`` > ``NM_FILES_WORKERS`` owner
    override > runtime-tune sizing envelope (profile-aware) > CPU
    count. ``0``/negative from the owner means unlimited — sized to
    the work itself. Capability is invariant: every profile runs
    the same scan/hash/index; only width adapts.
    """
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get("NM_FILES_WORKERS") or "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        chosen = _tune_workers()
    if chosen is None or chosen <= 0:
        # Unlimited owner override / no tune: size to the work.
        base = max(8, (os.cpu_count() or 4) * 4)
        chosen = max(base, items or 0)
    if items is not None:
        chosen = min(chosen, max(1, items))
    return max(1, int(chosen))


_tune_cache: dict[str, Any] = {"at": 0.0, "workers": None}
_tune_lock = threading.Lock()


def _tune_workers() -> int | None:
    """Profile-aware lane width from the runtime tune, cached.

    ``build_tune`` probes the machine; lanes must never pay that
    per call. Cached 30 s; owner env override bypasses entirely.
    """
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
                 capture_errors: bool = False) -> list[Any]:
    """Run ``fn`` over ``items`` on parallel lanes, order preserved.

    Per-key ordering: result *i* answers item *i* however the lanes
    finish. With ``capture_errors`` a failing item yields
    ``{"ok": False, "error": ...}`` in its slot instead of sinking
    the batch (recovery); without it the first failure in input
    order raises, deterministically.
    """
    seq = list(items)
    if not seq:
        return []
    width = resolve_workers(workers, items=len(seq))
    if width == 1 or len(seq) == 1:
        out = []
        for item in seq:
            try:
                out.append(fn(item))
            except Exception as exc:  # noqa: BLE001
                if not capture_errors:
                    raise
                out.append({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
        return out
    with ThreadPoolExecutor(max_workers=width,
                            thread_name_prefix="files-lane", work_kind="unknown") as pool:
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


# ---------------------------------------------------------------------------
# Health / status / QA
# ---------------------------------------------------------------------------

def files_health(store: Any = None) -> dict[str, Any]:
    """Department health: specialists, store, index, metrics, learning."""
    from .kinds import KINDS

    report: dict[str, Any] = {
        "department": DEPARTMENT,
        "status": "ok",
        "specialists": SPECIALISTS,
        "kinds": sorted(KINDS()),
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "lanes": {"workers": resolve_workers(),
                  "owner_override_env": "NM_FILES_WORKERS"},
    }
    if store is not None:
        try:
            report["store"] = store.stats()
            index = store.load_index()
            report["index"] = {
                "present": index is not None,
                "entries": len((index or {}).get("entries") or {}),
                "schema": (index or {}).get("schema"),
                "recovery": (index or {}).get("recovery", []),
            }
            if report["index"]["recovery"]:
                report["status"] = "degraded-recovered"
        except Exception as exc:  # noqa: BLE001 — health never raises
            report["status"] = "degraded"
            report["store_error"] = f"{type(exc).__name__}: {exc}"
    return report


def qa_self_check() -> dict[str, Any]:
    """QA gate: taxonomy, shelf safety, lanes, learning wiring."""
    from .file import File, FileError
    from .kinds import kind_for, register_kind, shelf_for_kind
    from .store import FileStore

    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    check("taxonomy-known", kind_for("a.pdf")[0] == "document")
    check("taxonomy-fallback", kind_for("a.zzzunknown")[0] == "download")
    from .kinds import unregister_kind

    register_kind("qa-probe", "files-qa", ["qaprobe"])
    try:
        check("taxonomy-open",
              kind_for("a.qaprobe") == ("qa-probe", "files-qa")
              and shelf_for_kind("qa-probe") == "files-qa")
    finally:
        unregister_kind("qa-probe")
    with tempfile.TemporaryDirectory() as tmp:
        store = FileStore(None, root=Path(tmp) / "files")
        try:
            store.shelf_dir("../escape")
            check("shelf-escape-refused", False, "no refusal raised")
        except FileError:
            check("shelf-escape-refused", True)
        f = File(Path(tmp) / "x.txt", data=b"hello")
        check("hash-identity", len(f.hash()) == 64 and f.sendable)
    ordered = parallel_map(lambda n: n * n, range(50), workers=8)
    check("lanes-ordered", ordered == [n * n for n in range(50)])
    captured = parallel_map(
        lambda n: 1 // n, [1, 0, 2], workers=3, capture_errors=True)
    check("lanes-error-isolated",
          captured[0] == 1 and captured[1].get("ok") is False
          and captured[2] == 0)
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    outcome = record_outcome("qa_self_check", True,
                             detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict))
    return {"department": DEPARTMENT,
            "ok": all(c["ok"] for c in checks), "checks": checks}


# ---------------------------------------------------------------------------
# Standalone proof: demo pipeline + parallel speed proof
# ---------------------------------------------------------------------------

class _DemoSettings:
    """Minimal settings seam so the proof runs with no live system."""

    def __init__(self, home: Path) -> None:
        self.home_path = home
        self.workspace_dir = home / "workspace"

    def resolve(self, rel: str) -> Path:
        return self.home_path / rel


class _DemoContext:
    def __init__(self, home: Path) -> None:
        self.settings = _DemoSettings(home)


def self_proof(*, files: int = 24, size_kib: int = 2048) -> dict[str, Any]:
    """Standalone proof in an isolated temp home.

    Intake → shelve → parallel index/hash → search → dedupe →
    verify → pack → unpack, plus serial-vs-parallel hash timing on
    the same bytes. Raises on any failed step; the caller reports.
    """
    from .chat import file_action
    from .file import File
    from .store import FileStore

    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="nm-files-proof-") as tmp:
        home = Path(tmp)
        ctx = _DemoContext(home)
        downloads = home / "data" / "downloads"
        downloads.mkdir(parents=True)
        unit = b"nomorals-files-proof\n"
        payload = (unit * (size_kib * 1024 // len(unit) + 1))[
            : size_kib * 1024]
        for i in range(files):
            (downloads / f"proof-{i:02d}.txt").write_bytes(
                payload + f"\n{i}\n".encode())
        # One exact duplicate pair for the dedupe specialist.
        (downloads / "proof-dupe.txt").write_bytes(payload + b"\n0\n")
        store = FileStore(ctx)
        shelved = [store.shelve(f"downloads:{p.name}")
                   for p in sorted(downloads.iterdir())]

        # Speed proof: same bytes, serial hash vs parallel lanes.
        # Warm lane sizing first so tune probing is not timed.
        resolve_workers(items=len(shelved))
        paths = [f.path for f in shelved]
        t0 = time.perf_counter()
        serial = [File(p).hash() for p in paths]
        serial_s = time.perf_counter() - t0
        t0 = time.perf_counter()
        parallel = parallel_map(lambda p: File(p).hash(), paths)
        parallel_s = time.perf_counter() - t0
        assert serial == parallel, "parallel hashes differ from serial"

        index = store.scan_index()
        assert index["entries"], "index empty after shelving"
        # Incremental speed proof: unchanged bytes reuse indexed
        # hashes, so a re-scan is stat-only.
        t0 = time.perf_counter()
        rescan = store.scan_index()
        rescan_s = time.perf_counter() - t0
        assert rescan["cache_hits"] == len(index["entries"]), \
            "re-scan did not reuse indexed hashes"
        found = store.search("proof-01")
        assert found["count"] >= 1, "search missed a shelved file"
        dupes = store.duplicates()
        assert dupes["groups"], "dedupe missed the duplicate pair"
        verdict = store.verify()
        assert verdict["ok"], f"verify failed: {verdict}"
        packed = file_action(ctx, "pack",
                             refs=tuple(f"files:{f.shelf}/{f.name}"
                                        for f in shelved[:3]),
                             title="proof-pack", store=store)
        assert packed.get("ok"), f"pack failed: {packed}"
        pack_path = packed["pack"]["path"]
        rel_pack = str(Path(pack_path).relative_to(home / "data" / "files"))
        unpacked = file_action(ctx, "unpack",
                               ref=f"files:{rel_pack}",
                               shelf="files-unpacked-proof", store=store)
        assert unpacked.get("ok"), f"unpack failed: {unpacked}"
        qa = qa_self_check()
        assert qa["ok"], f"qa failed: {qa}"
        result = {
            "department": DEPARTMENT, "ok": True,
            "files_shelved": len(shelved),
            "index_entries": len(index["entries"]),
            "index_workers": index["workers"],
            "search_hits": found["count"],
            "duplicate_groups": len(dupes["groups"]),
            "verify_ok": verdict["ok"],
            "pack": pack_path.rsplit("/", 1)[-1],
            "unpacked": unpacked["unpack"].get("extracted"),
            "speed": {
                "serial_hash_s": round(serial_s, 4),
                "parallel_hash_s": round(parallel_s, 4),
                "speedup": round(serial_s / parallel_s, 2)
                if parallel_s else None,
                "workers": resolve_workers(items=len(paths)),
                "hashes_equal": serial == parallel,
                "cold_index_s": index["elapsed_s"],
                "cached_rescan_s": round(rescan_s, 4),
                "cache_hits": rescan["cache_hits"],
                "note": "hash lanes parallelise IO/latency-bound "
                        "scans; on a CPU-starved box serial hashing "
                        "of cached bytes can win — measured, not "
                        "asserted. Incremental re-scan is stat-only.",
            },
            "qa": qa,
            "health_status": files_health(store)["status"],
            "elapsed_s": round(time.perf_counter() - started, 3),
        }
    record_outcome("standalone_proof", True,
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return result


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m nomorals.files [demo|doctor|health|json]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.files",
        description="Files department standalone proof / doctor.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "health", "json"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "health":
            print(json.dumps(files_health(), indent=2, default=str))
            return 0
        if args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": files_health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        proof = self_proof()
        if args.action == "json":
            print(json.dumps(proof, indent=2, default=str))
        else:
            sp = proof["speed"]
            print(f"files department standalone proof: ok "
                  f"({proof['files_shelved']} shelved, "
                  f"{proof['index_entries']} indexed on "
                  f"{proof['index_workers']} lanes, "
                  f"serial hash {sp['serial_hash_s']}s vs parallel "
                  f"{sp['parallel_hash_s']}s (hashes equal), "
                  f"cached re-scan {sp['cached_rescan_s']}s "
                  f"({sp['cache_hits']} cache hits), "
                  f"verify ok, pack/unpack ok, qa ok)")
        return 0
    except Exception as exc:  # noqa: BLE001 — named failure, exit 1
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}")
        print(f"files department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
