"""Run-journal department: durable execution history + replay.

Run workdirs hold files and metrics count in memory, but until
now there was no durable, queryable record of *what ran*: which
language, which code (hash, never the code itself by default),
exit code, timeout, wall time, sandbox backend, harvested files.
This journal is that record: append-only JSONL (schema-versioned,
rotation with owner-set retention, corrupt-line recovery
reported), aggregate queries (per-language success/timeout rates,
latency percentiles), and replay specs — a stored run can be
re-executed deterministically when the owner kept the code, or
identified by hash when they did not.

Privacy: code text is stored only when ``store_code=True`` is
explicitly chosen; the default record carries its SHA-256.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Optional, Sequence

__all__ = [
    "JOURNAL_SCHEMA",
    "RunJournal",
    "aggregate_runs",
    "code_hash",
    "percentile",
    "replay_spec",
]

JOURNAL_SCHEMA = 1


def _record(action: str, success: bool, *, detail: str = "",
            status: Optional[str] = None) -> None:
    """Department-learning hook, fail-open, true labels."""
    try:
        from ..department import record_outcome

        record_outcome(action, success, detail=detail, status=status)
    except Exception:  # noqa: BLE001 — fail-open by contract
        pass


def code_hash(code: str) -> str:
    """SHA-256 identity of a code snippet (no code stored)."""
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def percentile(values: Sequence[float], pct: float) -> float:
    """Nearest-rank percentile; empty input is honestly 0.0."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, int(round(pct / 100.0 * len(ordered))))
    return float(ordered[min(rank, len(ordered)) - 1])


def aggregate_runs(records: Iterable[dict[str, Any]]
                   ) -> dict[str, Any]:
    """Per-language and overall run truth from journal records."""
    total = 0
    ok = 0
    timeouts = 0
    by_language: dict[str, dict[str, Any]] = {}
    walls: list[float] = []
    backends: Counter[str] = Counter()
    for record in records:
        total += 1
        lang = str(record.get("language") or "unknown")
        row = by_language.setdefault(
            lang, {"runs": 0, "ok": 0, "failed": 0, "timeouts": 0})
        row["runs"] += 1
        if record.get("ok"):
            ok += 1
            row["ok"] += 1
        else:
            row["failed"] += 1
        if record.get("timed_out"):
            timeouts += 1
            row["timeouts"] += 1
        wall = record.get("wall_s")
        if isinstance(wall, (int, float)):
            walls.append(float(wall))
        backends[str(record.get("backend") or "")] += 1
    for row in by_language.values():
        row["success_rate"] = round(
            row["ok"] / row["runs"], 4) if row["runs"] else 0.0
    return {
        "total": total, "ok": ok, "failed": total - ok,
        "timeouts": timeouts,
        "success_rate": round(ok / total, 4) if total else 0.0,
        "by_language": dict(sorted(by_language.items())),
        "backends": dict(backends.most_common()),
        "wall_s": {"count": len(walls),
                   "mean": round(sum(walls) / len(walls), 4)
                   if walls else 0.0,
                   "p50": percentile(walls, 50),
                   "p95": percentile(walls, 95),
                   "max": max(walls) if walls else 0.0},
    }


def replay_spec(record: dict[str, Any]) -> dict[str, Any]:
    """Re-execution spec for a journal record.

    ``replayable`` is True only when the code itself was stored;
    otherwise the spec carries the hash so the owner can supply
    the identical code and verify it before running.
    """
    code = record.get("code") or ""
    return {
        "replayable": bool(code),
        "code": code,
        "code_hash": record.get("code_hash") or (
            code_hash(code) if code else ""),
        "language": record.get("language") or "",
        "timeout": record.get("timeout"),
        "stdin": record.get("stdin") or "",
        "args": list(record.get("args") or []),
        "note": ("stored code replays exactly" if code else
                 "code not stored (hash only); supply identical "
                 "code and verify the hash"),
    }


class RunJournal:
    """Append-only JSONL run journal with rotation + recovery."""

    def __init__(self, path: str | Path, *,
                 max_bytes: int = 10_000_000,
                 keep: int = 5,
                 store_code: bool = False) -> None:
        self.path = Path(path)
        self.max_bytes = int(max_bytes)
        self.keep = int(keep)
        self.store_code = bool(store_code)
        self._lock = threading.Lock()
        self.appended = 0
        self.rotations = 0
        self.recovery: list[str] = []
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def append_result(self, result: Mapping[str, Any], *,
                      code: str = "", timeout: Optional[float] = None,
                      stdin: str = "",
                      args: Sequence[str] = ()) -> dict[str, Any]:
        """Journal one ``CodeRunner.run`` result dict."""
        record = {
            "schema": JOURNAL_SCHEMA,
            "at_s": time.time(),
            "language": result.get("language") or "",
            "ok": bool(result.get("ok")),
            "exit_code": result.get("exit_code"),
            "timed_out": bool(result.get("timed_out")),
            "wall_s": result.get("wall_s")
            or result.get("seconds"),
            "backend": result.get("backend") or "",
            "files": list(result.get("files") or []),
            "code_hash": code_hash(code) if code else "",
            "timeout": timeout,
            "stdin": stdin,
            "args": list(args),
        }
        if self.store_code and code:
            record["code"] = code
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
        while self.path.with_name(
                f"{self.path.name}.{index}").exists():
            index += 1
        if self.keep > 0 and index > self.keep:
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
        _record("run_journal_rotate", True,
                detail=f"{self.path} -> .{index}")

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

    def records(self, *, language: str = "",
                only_failed: bool = False,
                since_s: Optional[float] = None
                ) -> Iterator[dict[str, Any]]:
        """Stream records oldest-first; corruption is reported."""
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
                        continue
                    if language and record.get("language") != language:
                        continue
                    if only_failed and record.get("ok"):
                        continue
                    if since_s is not None and float(
                            record.get("at_s") or 0) < since_s:
                        continue
                    yield record

    def aggregate(self, **filters: Any) -> dict[str, Any]:
        """Aggregate over the journal (see :func:`aggregate_runs`)."""
        try:
            result = aggregate_runs(self.records(**filters))
        except Exception as exc:  # noqa: BLE001 — recorded failure
            _record("run_journal_aggregate", False,
                    detail=f"{type(exc).__name__}: {exc}",
                    status="errored")
            raise
        result["recovery"] = list(self.recovery)
        _record("run_journal_aggregate", True,
                detail=f"runs={result['total']} ok={result['ok']}")
        return result

    def last(self, count: int = 10) -> list[dict[str, Any]]:
        """Most recent ``count`` records, newest first."""
        rows = list(self.records())
        return list(reversed(rows[-max(0, int(count)):]))

    def stats(self) -> dict[str, Any]:
        """Journal status: files, sizes, counters, recovery."""
        files = self._files_oldest_first()
        return {"path": str(self.path), "schema": JOURNAL_SCHEMA,
                "files": [str(f) for f in files],
                "bytes": sum(f.stat().st_size for f in files
                             if f.exists()),
                "appended_this_process": self.appended,
                "rotations": self.rotations,
                "store_code": self.store_code,
                "recovery": list(self.recovery)}
