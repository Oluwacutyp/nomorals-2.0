"""Durable review archive — reviews that survive the week they describe.

Building a review was possible; *keeping* one was not: weekly and
monthly reviews rendered and vanished, so trend/compare/quarterly
had nothing to stand on.  This organ is the archive: schema-versioned
JSON store, atomic durable saves with a ``.bak`` recovery copy,
storeguard quarantine for corrupt bytes, per-path locking for
parallel lanes, and period aggregation (monthly / quarterly /
yearly / custom) over archived weeks.

Retention is the owner's: unlimited by default, ``prune(keep=N)``
only when the owner asks.  Nothing here invents a week that was
never archived — period reports name how many weeks they cover.
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Iterable, Sequence

from ..core.logging_setup import get_logger
from ..core.storeguard import StoreUnreadableError, read_json_file
from .review import (
    MonthlyReview,
    WeeklyReview,
    _coerce_weekly,
    build_monthly_review,
    render_markdown,
)

_log = get_logger("nomorals.reviews.archive")

__all__ = ["ReviewArchive", "ArchiveError", "archive_path",
           "build_period_review", "SCHEMA_VERSION"]

SCHEMA_VERSION = 1

_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def _path_lock(path: Path) -> threading.RLock:
    key = str(path.resolve()) if path.parent.exists() else str(path)
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.RLock())


class ArchiveError(ValueError):
    """An archive operation refused in words."""


def archive_path(settings: Any = None) -> Path:
    """Archive path: owner env > settings home > NM_HOME."""
    raw = (os.environ.get("NM_REVIEWS_ARCHIVE") or "").strip()
    if raw:
        return Path(raw).expanduser()
    if settings is not None:
        home = getattr(settings, "home_path", None) or getattr(
            settings, "home", None)
        if home is not None and not isinstance(home, (str, Path)):
            raise ArchiveError("home_path must be a path string")
        if home and str(home).strip():
            return Path(home).expanduser() / "reviews" / "archive.json"
    home = (os.environ.get("NM_HOME") or "").strip() or "~/.nomorals"
    return Path(home).expanduser() / "reviews" / "archive.json"


def _atomic_write(path: Path, payload: dict[str, Any]) -> None:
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


class ReviewArchive:
    """Persistent weekly/monthly review store."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path is not None else archive_path()
        self._lock = _path_lock(self.path)
        self._unreadable: BaseException | None = None
        self.recovered_from_backup = False
        self.migrated_from: int | None = None

    def _backup_path(self) -> Path:
        return self.path.with_suffix(self.path.suffix + ".bak")

    @staticmethod
    def _coerce(data: Any) -> tuple[dict[str, dict[str, Any]], int]:
        if isinstance(data, dict) and isinstance(
                data.get("reviews"), dict):
            return ({str(k): dict(v) for k, v in
                     data["reviews"].items() if isinstance(v, dict)},
                    int(data.get("version") or SCHEMA_VERSION))
        if isinstance(data, dict):  # v0 bare {id: review}
            return ({str(k): dict(v) for k, v in data.items()
                     if isinstance(v, dict)}, 0)
        if isinstance(data, list):
            rows = {}
            for row in data:
                if isinstance(row, dict) and row.get("id"):
                    rows[str(row["id"])] = dict(row)
            return rows, 0
        return {}, SCHEMA_VERSION

    def _load(self) -> dict[str, dict[str, Any]]:
        data, exc = read_json_file(
            self.path, site="reviews.archive._load", logger=_log)
        if exc is not None:
            bak_data, bak_exc = read_json_file(
                self._backup_path(), site="reviews.archive._load.bak",
                logger=_log)
            if bak_exc is None and bak_data is not None:
                rows, _ = self._coerce(bak_data)
                self._unreadable = None
                self.recovered_from_backup = True
                _log.warning(
                    "review archive %s unreadable (%s); recovered %d "
                    "reviews from backup", self.path, exc, len(rows))
                try:
                    _atomic_write(self.path, {
                        "version": SCHEMA_VERSION, "reviews": rows})
                except OSError:
                    pass
                return rows
            self._unreadable = exc
            return {}
        if data is not None:
            self._unreadable = None
            rows, version = self._coerce(data)
            if version < SCHEMA_VERSION:
                self.migrated_from = version
            return rows
        return {}

    def _save(self, rows: dict[str, dict[str, Any]]) -> None:
        if self._unreadable is not None:
            raise StoreUnreadableError(
                f"review archive {self.path} is unreadable "
                f"({self._unreadable}); bytes quarantined — refusing "
                "to overwrite them")
        payload = {"version": SCHEMA_VERSION, "reviews": rows}
        _atomic_write(self.path, payload)
        if (os.environ.get("NM_REVIEWS_ARCHIVE_BACKUP") or "1").strip() \
                not in ("0", "false", "no"):
            try:
                _atomic_write(self._backup_path(), payload)
            except OSError as exc:
                _log.warning("review archive backup failed: %s", exc)

    def _record(self, action: str, success: bool, detail: str = "") -> None:
        try:
            from .department import record_outcome

            record_outcome(action, success, detail=detail,
                           status=None if success else "errored")
        except Exception:  # noqa: BLE001 — fail-open learning
            pass

    # ── CRUD ─────────────────────────────────────────────────────
    @staticmethod
    def review_id(review: Any) -> str:
        """Stable id: weekly by week_start, monthly by period label."""
        if isinstance(review, WeeklyReview):
            return f"weekly:{int(review.week_start)}"
        if isinstance(review, MonthlyReview):
            first = review.weeks[0].week_start if review.weeks else 0
            return f"monthly:{int(first)}:{review.week_count}"
        if isinstance(review, dict):
            rid = review.get("id")
            if rid is not None:
                if not isinstance(rid, str) or not rid.strip():
                    raise ArchiveError("review id must be a non-empty string")
                return rid
            kind = review.get("kind") or "weekly"
            if not isinstance(kind, str) or not kind.strip():
                raise ArchiveError("review kind must be a non-empty string")
            start = review.get("week_start") or 0
            if isinstance(start, bool) or not isinstance(start, (int, float)):
                raise ArchiveError("week_start must be a number")
            return f"{kind}:{int(start)}"
        raise ArchiveError(f"cannot archive {type(review).__name__}")

    def put(self, review: Any, *, kind: str | None = None) -> dict[str, Any]:
        if isinstance(review, (WeeklyReview, MonthlyReview)):
            payload = review.to_dict()
            kind = kind or ("weekly" if isinstance(review, WeeklyReview)
                            else "monthly")
            if isinstance(review, MonthlyReview):
                payload["weeks"] = [w.to_dict() for w in review.weeks]
            payload["markdown"] = render_markdown(review)
        elif isinstance(review, dict):
            payload = dict(review)
            kind = kind or payload.get("kind") or "weekly"
            if not isinstance(kind, str) or not kind.strip():
                raise ArchiveError("review kind must be a non-empty string")
        else:
            raise ArchiveError(
                f"cannot archive {type(review).__name__}")
        rid = self.review_id(review)
        payload.update({"id": rid, "kind": kind,
                        "archived_at": time.time()})
        with self._lock:
            rows = self._load()
            rows[rid] = payload
            self._save(rows)
        self._record("archive_put", True, detail=rid)
        return dict(payload)

    def put_many(self, reviews: Iterable[Any]) -> dict[str, Any]:
        """One transaction, per-item isolation."""
        rows_in = list(reviews)
        prepared: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        for i, review in enumerate(rows_in):
            try:
                if isinstance(review, (WeeklyReview, MonthlyReview)):
                    payload = review.to_dict()
                    kind = ("weekly" if isinstance(review, WeeklyReview)
                            else "monthly")
                    if isinstance(review, MonthlyReview):
                        payload["weeks"] = [w.to_dict()
                                            for w in review.weeks]
                    payload["markdown"] = render_markdown(review)
                elif isinstance(review, dict):
                    payload = dict(review)
                    kind = str(payload.get("kind") or "weekly")
                else:
                    raise ArchiveError(
                        f"cannot archive {type(review).__name__}")
                payload.update({"id": self.review_id(review),
                                "kind": kind,
                                "archived_at": time.time()})
                prepared.append(payload)
            except Exception as exc:  # noqa: BLE001
                errors.append({"index": i,
                               "error": f"{type(exc).__name__}: {exc}"})
        if prepared:
            with self._lock:
                rows = self._load()
                for payload in prepared:
                    rows[payload["id"]] = payload
                self._save(rows)
        self._record("archive_put_many", not errors,
                     detail=f"{len(prepared)}/{len(rows_in)}")
        return {"ok": not errors, "archived": len(prepared),
                "errors": errors, "total": len(rows_in)}

    def get(self, review_id: str) -> dict[str, Any] | None:
        if not isinstance(review_id, str) or not review_id.strip():
            raise ArchiveError("review id must be a non-empty string")
        with self._lock:
            row = self._load().get(review_id)
        return dict(row) if row else None

    def remove(self, review_id: str) -> bool:
        if not isinstance(review_id, str) or not review_id.strip():
            raise ArchiveError("review id must be a non-empty string")
        with self._lock:
            rows = self._load()
            if review_id not in rows:
                return False
            del rows[review_id]
            self._save(rows)
        return True

    def list(self, *, kind: str = "",
             limit: int = 0) -> list[dict[str, Any]]:
        """Archived reviews, chronological. ``limit<=0`` = all."""
        if not isinstance(kind, str):
            raise ArchiveError("kind must be a string")
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ArchiveError("limit must be an integer")
        with self._lock:
            rows = [dict(r) for r in self._load().values()]
        if kind:
            rows = [r for r in rows if r.get("kind") == kind]
        rows.sort(key=lambda r: (float(r.get("week_start") or 0),
                                 str(r.get("id"))))
        return rows if limit <= 0 else rows[-limit:]

    def search(self, query: str) -> list[dict[str, Any]]:
        if not isinstance(query, str):
            raise ArchiveError("query must be a string")
        needle = query.casefold()
        if not needle:
            return self.list()
        return [r for r in self.list()
                if needle in json.dumps(r, default=str).casefold()]

    def weeks(self) -> list[WeeklyReview]:
        """Archived weekly reviews as objects, chronological."""
        out = []
        for row in self.list(kind="weekly"):
            coerced = _coerce_weekly(row)
            if coerced is not None:
                out.append(coerced)
        return out

    def prune(self, *, keep: int) -> int:
        """Owner-asked retention: keep the newest ``keep`` reviews.
        ``keep <= 0`` keeps everything (unlimited default)."""
        if isinstance(keep, bool) or not isinstance(keep, int):
            raise ArchiveError("keep must be an integer")
        if keep <= 0:
            return 0
        with self._lock:
            rows = self._load()
            ordered = sorted(
                rows.values(),
                key=lambda r: (float(r.get("week_start") or 0),
                               str(r.get("id"))))
            excess = ordered[:-keep] if len(ordered) > keep else []
            for row in excess:
                rows.pop(str(row["id"]), None)
            if excess:
                self._save(rows)
            return len(excess)

    # ── trend / compare / period ─────────────────────────────────
    def trend(self) -> dict[str, Any]:
        weeks = self.weeks()
        return {
            "weeks": len(weeks),
            "reliability": [
                {"week_label": w.week_label, "kept": w.kept,
                 "broken": w.broken, "reliability": w.reliability}
                for w in weeks],
            "wins": [len(w.wins) for w in weeks],
            "slipped": [len(w.slipped) for w in weeks],
            "blocked": [len(w.blocked) for w in weeks],
            "focus_seconds": [
                float((w.focus_totals or {}).get("total_seconds") or 0)
                for w in weeks],
        }

    def compare(self, first_id: str, second_id: str) -> dict[str, Any]:
        first, second = self.get(first_id), self.get(second_id)
        if first is None or second is None:
            missing = first_id if first is None else second_id
            raise ArchiveError("unknown archived review")

        def facts(row: dict[str, Any]) -> dict[str, Any]:
            return {"id": row["id"], "week_label": row.get("week_label"),
                    "wins": len(row.get("wins") or []),
                    "slipped": len(row.get("slipped") or []),
                    "blocked": len(row.get("blocked") or []),
                    "kept": row.get("kept"), "broken": row.get("broken"),
                    "reliability": row.get("reliability"),
                    "focus_seconds": float(
                        (row.get("focus_totals") or {}).get(
                            "total_seconds") or 0)}
        a, b = facts(first), facts(second)
        delta = {k: (b[k] - a[k]) for k in
                 ("wins", "slipped", "blocked", "focus_seconds")
                 if isinstance(a[k], (int, float))
                 and isinstance(b[k], (int, float))}
        return {"first": a, "second": b, "delta_second_minus_first": delta}

    def period(self, *, weeks: int = 4) -> dict[str, Any]:
        """Aggregate the newest ``weeks`` archived weeks."""
        if isinstance(weeks, bool) or not isinstance(weeks, int):
            raise ArchiveError("weeks must be an integer")
        archived = self.weeks()
        selected = archived[-weeks:] if weeks > 0 else archived
        return build_period_review(selected,
                                   label=f"last {len(selected)} weeks")

    def stats(self) -> dict[str, Any]:
        with self._lock:
            rows = self._load()
            unreadable = self._unreadable
        kinds: dict[str, int] = {}
        for row in rows.values():
            kinds[str(row.get("kind") or "?")] = \
                kinds.get(str(row.get("kind") or "?"), 0) + 1
        return {"path": str(self.path),
                "schema_version": SCHEMA_VERSION,
                "reviews": len(rows), "kinds": kinds,
                "backup_exists": self._backup_path().exists(),
                "recovered_from_backup": self.recovered_from_backup,
                "migrated_from": self.migrated_from,
                "unreadable": str(unreadable) if unreadable else None}

    def doctor(self) -> dict[str, Any]:
        stats = self.stats()
        ok = stats["unreadable"] is None
        return {"ok": ok, "department": "reviews", "archive": stats,
                "repair": ("recovered from backup"
                           if self.recovered_from_backup else
                           "none needed" if ok else
                           "main + backup unreadable; bytes quarantined")}


def build_period_review(weeks: Sequence[Any], *,
                        label: str = "") -> dict[str, Any]:
    """Monthly/quarterly/yearly aggregation over weekly reviews.

    Reuses the monthly aggregator (one truth) and names coverage
    honestly: ``weeks_covered`` is what was actually supplied.
    """
    monthly = build_monthly_review(weeks=list(weeks)) if weeks else None
    if monthly is None:
        return {"ok": False, "label": label, "weeks_covered": 0,
                "error": "no weekly reviews supplied; nothing invented"}
    out = monthly.to_dict()
    out.update({"ok": True, "label": label or monthly.period_label,
                "weeks_covered": monthly.week_count,
                "markdown": render_markdown(monthly)})
    return out
