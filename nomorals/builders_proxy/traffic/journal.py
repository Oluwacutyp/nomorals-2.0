"""Access-journal department: durable proxy traffic truth.

Local metrics count in memory and die with the process; a real
deployment edge keeps an access journal that survives restarts:
append-only JSONL records (schema-versioned), size-based
rotation with owner-set retention (0 = unlimited), corrupt-line
recovery that reports instead of hiding, and aggregate queries
(status classes, per-route/backend counts, latency percentiles,
error rate) computed in one streaming pass — the journal can be
far larger than memory.  Appends are lock-serialised per journal
object and flushed; a crash loses at most the in-flight record,
never the file.

Privacy posture: the journal records request metadata the owner
chooses to log (method/path/status/latency/backend/client key);
headers and bodies are never recorded by default.
"""

from __future__ import annotations

import json
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Iterator, Optional, Sequence

__all__ = [
    "JOURNAL_SCHEMA",
    "AccessJournal",
    "aggregate_records",
    "percentile",
]

JOURNAL_SCHEMA = 1


def _record(action: str, success: bool, *, detail: str = "",
            status: Optional[str] = None) -> None:
    """Department-learning hook, fail-open."""
    try:
        from ..department import record_outcome

        record_outcome(action, success, detail=detail, status=status)
    except Exception:  # noqa: BLE001 — fail-open by contract
        pass


def percentile(values: Sequence[float], pct: float) -> float:
    """Nearest-rank percentile; empty input is honestly 0.0."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, int(round(pct / 100.0 * len(ordered))))
    return float(ordered[min(rank, len(ordered)) - 1])


def aggregate_records(records: Iterable[dict[str, Any]]
                      ) -> dict[str, Any]:
    """Aggregate journal records: counts, errors, latency truth."""
    total = 0
    status_classes: Counter[str] = Counter()
    routes: Counter[str] = Counter()
    backends: Counter[str] = Counter()
    methods: Counter[str] = Counter()
    latencies: list[float] = []
    bytes_total = 0
    errors = 0
    for record in records:
        total += 1
        status = int(record.get("status") or 0)
        status_classes[f"{status // 100}xx"] += 1
        if status >= 500 or record.get("error"):
            errors += 1
        routes[str(record.get("route") or record.get("path")
                   or "/")] += 1
        backends[str(record.get("backend") or "")] += 1
        methods[str(record.get("method") or "GET")] += 1
        latency = record.get("latency_ms")
        if isinstance(latency, (int, float)):
            latencies.append(float(latency))
        size = record.get("bytes")
        if isinstance(size, (int, float)):
            bytes_total += int(size)
    return {
        "total": total,
        "errors": errors,
        "error_rate": round(errors / total, 4) if total else 0.0,
        "status_classes": dict(sorted(status_classes.items())),
        "methods": dict(methods.most_common()),
        "top_routes": dict(routes.most_common(20)),
        "backends": dict(backends.most_common()),
        "bytes_total": bytes_total,
        "latency_ms": {
            "count": len(latencies),
            "mean": round(sum(latencies) / len(latencies), 3)
            if latencies else 0.0,
            "p50": percentile(latencies, 50),
            "p95": percentile(latencies, 95),
            "p99": percentile(latencies, 99),
            "max": max(latencies) if latencies else 0.0,
        },
    }


class AccessJournal:
    """Append-only JSONL access journal with rotation + recovery.

    ``max_bytes`` (0 = unlimited) triggers rotation to
    ``<name>.1``, ``<name>.2`` … keeping ``keep`` files
    (0 = unlimited retention).  Owner-set, no ceiling.
    """

    def __init__(self, path: str | Path, *,
                 max_bytes: int = 10_000_000,
                 keep: int = 5) -> None:
        self.path = Path(path)
        self.max_bytes = int(max_bytes)
        self.keep = int(keep)
        self._lock = threading.Lock()
        self.appended = 0
        self.rotations = 0
        self.recovery: list[str] = []
        self.path.parent.mkdir(parents=True, exist_ok=True)

    # -- writing ------------------------------------------------------
    def append(self, *, method: str = "GET", path: str = "/",
               status: int = 200, latency_ms: Optional[float] = None,
               backend: str = "", route: str = "",
               client_key: str = "", bytes_sent: int = 0,
               error: str = "",
               at_s: Optional[float] = None) -> dict[str, Any]:
        """Append one record; returns the record as written."""
        record = {
            "schema": JOURNAL_SCHEMA,
            "at_s": time.time() if at_s is None else float(at_s),
            "method": method, "path": path, "route": route or path,
            "status": int(status), "latency_ms": latency_ms,
            "backend": backend, "client_key": client_key,
            "bytes": int(bytes_sent), "error": error,
        }
        line = json.dumps(record, sort_keys=True) + "\n"
        with self._lock:
            self._rotate_locked(len(line.encode("utf-8")))
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(line)
                handle.flush()
            self.appended += 1
        return record

    def _rotate_locked(self, incoming_bytes: int) -> None:
        if self.max_bytes <= 0 or not self.path.exists():
            return
        try:
            size = self.path.stat().st_size
        except OSError:
            return
        if size == 0 or size + incoming_bytes <= self.max_bytes:
            return
        index = 1
        while (self.path.with_name(
                f"{self.path.name}.{index}").exists()):
            index += 1
        if self.keep > 0 and index > self.keep:
            # Shift down: drop the oldest, renumber the rest.
            oldest = self.path.with_name(
                f"{self.path.name}.{self.keep}")
            try:
                oldest.unlink()
            except OSError as exc:
                self.recovery.append(f"rotation unlink: {exc}")
            for n in range(self.keep - 1, 0, -1):
                src = self.path.with_name(f"{self.path.name}.{n}")
                if src.exists():
                    src.rename(self.path.with_name(
                        f"{self.path.name}.{n + 1}"))
            index = 1
        self.path.rename(
            self.path.with_name(f"{self.path.name}.{index}"))
        self.rotations += 1
        _record("journal_rotate", True,
                detail=f"{self.path} -> .{index}")

    # -- reading --------------------------------------------------------
    def _files_oldest_first(self) -> list[Path]:
        rotated = []
        index = 1
        while True:
            candidate = self.path.with_name(
                f"{self.path.name}.{index}")
            if not candidate.exists():
                break
            rotated.append(candidate)
            index += 1
        return list(reversed(rotated)) + \
            ([self.path] if self.path.exists() else [])

    def records(self, *, since_s: Optional[float] = None,
                status_min: int = 0,
                route_prefix: str = "") -> Iterator[dict[str, Any]]:
        """Stream records oldest-first; corrupt lines are reported.

        Corrupt lines append to :attr:`recovery` (never silent)
        and are skipped — one bad line never loses the journal.
        """
        for file_path in self._files_oldest_first():
            try:
                handle = file_path.open(encoding="utf-8")
            except OSError as exc:
                self.recovery.append(f"unreadable {file_path}: {exc}")
                continue
            with handle:
                for line_no, line in enumerate(handle, 1):
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        record = json.loads(line)
                    except ValueError:
                        self.recovery.append(
                            f"corrupt line {file_path.name}:{line_no}")
                        continue
                    if not isinstance(record, dict):
                        self.recovery.append(
                            f"non-record {file_path.name}:{line_no}")
                        continue
                    if since_s is not None and float(
                            record.get("at_s") or 0) < since_s:
                        continue
                    if int(record.get("status") or 0) < status_min:
                        continue
                    if route_prefix and not str(
                            record.get("route") or "").startswith(
                                route_prefix):
                        continue
                    yield record

    def aggregate(self, **filters: Any) -> dict[str, Any]:
        """Aggregate over the journal (see :func:`aggregate_records`)."""
        started = time.perf_counter()
        try:
            result = aggregate_records(self.records(**filters))
        except Exception as exc:  # noqa: BLE001 — recorded failure
            _record("journal_aggregate", False,
                    detail=f"{type(exc).__name__}: {exc}",
                    status="errored")
            raise
        result["recovery"] = list(self.recovery)
        _record("journal_aggregate", True,
                detail=f"records={result['total']} "
                       f"errors={result['errors']}")
        result["elapsed_s"] = round(
            time.perf_counter() - started, 4)
        return result

    def stats(self) -> dict[str, Any]:
        """Journal status: files, sizes, counters, recovery."""
        files = self._files_oldest_first()
        return {"path": str(self.path), "schema": JOURNAL_SCHEMA,
                "files": [str(f) for f in files],
                "bytes": sum(f.stat().st_size for f in files
                             if f.exists()),
                "appended_this_process": self.appended,
                "rotations": self.rotations,
                "max_bytes": self.max_bytes, "keep": self.keep,
                "recovery": list(self.recovery)}
