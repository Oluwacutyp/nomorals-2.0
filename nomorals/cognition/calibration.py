"""Confidence calibration per (task, model).

A model that says "90% sure" and is right half the time is not 90%
sure — it is overconfident, and routing on its raw confidence will
over-trust it.  This module keeps the receipts: every recorded outcome
pairs the *predicted* confidence with what actually happened, and
from those pairs it computes:

- :meth:`CalibrationStore.brier_score` — mean squared error between
  predicted confidence and the 0/1 outcome (lower is better; 0 is
  perfect, 0.25 is coin-flip-at-0.5).
- :meth:`CalibrationStore.calibrated_confidence` — a corrected
  confidence.  Without a fresh prediction it is the Beta-shrunk
  empirical success rate (prior 0.5, strength 4 — unknown stays
  0.5).  With a fresh prediction it shifts that prediction by the
  model's measured over/under-confidence gap, shrunk by sample size,
  so a handful of observations barely move the number while a long
  track record moves it most of the way.
- :meth:`CalibrationStore.summary` — the owner-facing feed: per
  (task, model) rows with sample size, empirical rate, mean predicted
  confidence, Brier score, and the calibrated Brier (what the score
  *would* have been had the calibrated confidence been used).

Storage is SQLite-backed: every recorded outcome lands in the
``cog_calibration`` table of the same database the
:class:`TrajectoryStore` uses, so calibration survives restarts
instead of evaporating with the process. ``CalibrationStore(db)``
shares a database; ``CalibrationStore()`` (no argument) keeps the
old zero-arg construction working on its own ``:memory:`` database.
Callers that need durability pass the shared DB; callers that need
a rolling in-process view keep the default. The
:class:`TrajectoryStore` remains the durable record of *what
happened*; this table is the durable record of *what was predicted
vs what happened*.
"""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..storage.db import Database

__all__ = [
    "CalibrationRecord",
    "CalibrationStore",
    "PRIOR_CONFIDENCE",
    "PRIOR_STRENGTH",
    "SHRINKAGE_K",
]

#: DDL for the durable calibration table. Same database as the
#: TrajectoryStore's ``cog_trajectories`` — one file, one backup story.
_CALIBRATION_DDL = """
CREATE TABLE IF NOT EXISTS cog_calibration (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    task        TEXT NOT NULL DEFAULT '',
    model       TEXT NOT NULL DEFAULT '',
    predicted   REAL NOT NULL,
    success     INTEGER NOT NULL DEFAULT 0,
    created_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cog_cal_task_model
    ON cog_calibration(task, model, created_at);
"""

#: Prior confidence for a (task, model) pair with no data.
PRIOR_CONFIDENCE = 0.5
#: Pseudo-observations behind the prior (Beta strength).
PRIOR_STRENGTH = 4.0
#: Shrinkage constant: correction weight is n / (n + SHRINKAGE_K).
SHRINKAGE_K = 5.0


@dataclass
class CalibrationRecord:
    """One predicted-confidence / actual-outcome pair."""

    task: str
    model: str
    predicted: float
    success: bool
    created_at: float = 0.0


def _clamp(value: float, low: float = 0.01, high: float = 0.99) -> float:
    v = float(value)
    if not math.isfinite(v):
        raise ValueError(f"confidence {value!r} must be finite")
    return min(high, max(low, v))


class CalibrationStore:
    """SQLite-backed (task, model) calibration records.

    ``db`` accepts a :class:`Database`, a path, or ``None`` (own
    ``:memory:`` database — the old zero-arg construction). Pass the
    shared home database (or the TrajectoryStore's ``db``) to make
    calibration survive restarts. Writes are synchronous: callers
    read immediately after recording.
    """

    def __init__(self, db: Database | str | Path | None = None) -> None:
        if isinstance(db, Database):
            self.db = db
        else:
            self.db = Database(":memory:" if db is None else str(db))
        self.db.executescript(_CALIBRATION_DDL)
        self._lock = threading.RLock()

    # ── recording ────────────────────────────────────────────────────
    def record(
        self,
        task: str,
        model: str,
        predicted_confidence: float,
        success: bool,
        *,
        created_at: float | None = None,
    ) -> CalibrationRecord:
        """Record one outcome vs its predicted confidence.

        ``predicted_confidence`` must be in [0, 1]; ``success`` is the
        0/1 outcome.  Returns the stored record.
        """
        if isinstance(predicted_confidence, bool) or not isinstance(
                predicted_confidence, (int, float)):
            raise ValueError("predicted_confidence must be a number")
        if not isinstance(success, bool):
            raise ValueError("success must be a boolean")
        if not isinstance(task, str) or not isinstance(model, str):
            raise ValueError("task and model must be strings")
        predicted = float(predicted_confidence)
        if not 0.0 <= predicted <= 1.0:
            raise ValueError(
                f"predicted_confidence {predicted_confidence!r} must be in [0, 1]")
        rec = CalibrationRecord(
            task=task or "",
            model=model or "",
            predicted=predicted,
            success=bool(success),
            created_at=float(created_at if created_at is not None else time.time()),
        )
        with self._lock:
            self.db.execute(
                "INSERT INTO cog_calibration "
                "(task, model, predicted, success, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (rec.task, rec.model, rec.predicted,
                 1 if rec.success else 0, rec.created_at))
        return rec

    def record_many(self, rows: Any) -> int:
        """Record many (task, model, predicted, success[, created_at])
        rows in one locked pass — the calibration-loop replay path.

        Per-row record() paid a lock + INSERT round-trip each; replay
        of thousands of rows is one batch.  Invalid rows are skipped
        and not counted (replay honesty), never fatal."""
        prepared = []
        for row in rows or []:
            try:
                task, model, predicted, success = row[:4]
                created = row[4] if len(row) > 4 else None
                predicted = float(predicted)
                if not 0.0 <= predicted <= 1.0:
                    continue
                prepared.append((str(task or ""), str(model or ""),
                                 predicted, 1 if success else 0,
                                 float(created if created is not None
                                       else time.time())))
            except (TypeError, ValueError, IndexError):
                continue
        if not prepared:
            return 0
        with self._lock:
            for params in prepared:
                self.db.execute(
                    "INSERT INTO cog_calibration"
                    " (task, model, predicted, success, created_at)"
                    " VALUES (?, ?, ?, ?, ?)", params)
        return len(prepared)

    def prune(self, older_than_days: float = 90.0) -> int:
        """Drop calibration rows past the retention window.

        The table was append-only forever; calibration evidence older
        than the trajectory retention window cannot be replayed or
        acted on, so it is hygiene, not history.  Owner override:
        pass a larger window (or never call prune)."""
        cutoff = time.time() - float(older_than_days) * 86400.0
        with self._lock:
            cur = self.db.execute(
                "DELETE FROM cog_calibration WHERE created_at < ?",
                (cutoff,))
            return int(getattr(cur, "rowcount", 0) or 0)

    def records(
        self, task: str | None = None, model: str | None = None
    ) -> list[CalibrationRecord]:
        """Records for a (task, model) slice; ``None`` acts as wildcard."""
        sql = ("SELECT task, model, predicted, success, created_at "
               "FROM cog_calibration")
        where: list[str] = []
        params: list[Any] = []
        if task is not None:
            where.append("task = ?")
            params.append(task)
        if model is not None:
            where.append("model = ?")
            params.append(model)
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY created_at, id"
        with self._lock:
            rows = self.db.query(sql, params)
        return [
            CalibrationRecord(
                task=str(r["task"]), model=str(r["model"]),
                predicted=float(r["predicted"]),
                success=bool(r["success"]),
                created_at=float(r["created_at"]),
            )
            for r in rows
        ]

    def pairs(self) -> list[tuple[str, str]]:
        """Distinct (task, model) pairs with data, sorted."""
        with self._lock:
            rows = self.db.query(
                "SELECT DISTINCT task, model FROM cog_calibration")
        return sorted((str(r["task"]), str(r["model"])) for r in rows)

    # ── scoring ──────────────────────────────────────────────────────
    def empirical_rate(self, task: str, model: str) -> float | None:
        """Raw observed success rate for a slice, or None with no data."""
        rows = self.records(task, model)
        if not rows:
            return None
        return sum(1 for r in rows if r.success) / len(rows)

    def mean_predicted(self, task: str, model: str) -> float | None:
        """Mean predicted confidence for a slice, or None with no data."""
        rows = self.records(task, model)
        if not rows:
            return None
        return sum(r.predicted for r in rows) / len(rows)

    def brier_score(self, task: str, model: str) -> float | None:
        """Mean (predicted − outcome)² for a slice; None with no data.

        Lower is better.  A model that always says 0.5 scores 0.25;
        a perfect model scores 0.0.
        """
        rows = self.records(task, model)
        if not rows:
            return None
        total = sum((r.predicted - (1.0 if r.success else 0.0)) ** 2 for r in rows)
        return total / len(rows)

    def calibrated_confidence(
        self,
        task: str,
        model: str,
        predicted: float | None = None,
    ) -> float:
        """Corrected confidence for a (task, model) slice.

        - No data: returns ``predicted`` when given, else the 0.5 prior.
        - ``predicted is None``: Beta-shrunk empirical rate —
          ``(successes + prior * strength) / (n + strength)`` — so a
          1/1 slice reports ~0.5, not 1.0.
        - ``predicted`` given: shifts the prediction by the measured
          calibration gap (``empirical − mean_predicted``) times the
          shrinkage weight ``n / (n + SHRINKAGE_K)``, clamped to
          [0.01, 0.99].  More data → more correction; sparse data →
          prediction barely moves.
        """
        rows = self.records(task, model)
        if not rows:
            if predicted is None:
                return PRIOR_CONFIDENCE
            return _clamp(predicted)
        n = len(rows)
        successes = sum(1 for r in rows if r.success)
        if predicted is None:
            return (successes + PRIOR_CONFIDENCE * PRIOR_STRENGTH) / (
                n + PRIOR_STRENGTH)
        mean_pred = sum(r.predicted for r in rows) / n
        empirical = successes / n
        gap = empirical - mean_pred
        weight = n / (n + SHRINKAGE_K)
        return _clamp(float(predicted) + gap * weight)

    def calibrated_brier(self, task: str, model: str) -> float | None:
        """Brier score had the calibrated confidence been used.

        Each stored prediction is replaced by its calibrated value
        (same gap/shrinkage correction as
        :meth:`calibrated_confidence`) and the mean squared error is
        recomputed.  On systematically over/under-confident data this
        is lower than :meth:`brier_score` — that improvement *is* the
        evidence that calibration helps.  In-sample by construction;
        read it as "how much would correction have helped here", not
        as out-of-sample skill.
        """
        rows = self.records(task, model)
        if not rows:
            return None
        # One pass over rows already in hand.  The old loop called
        # calibrated_confidence() per record, which re-queried and
        # re-scanned the whole slice every time — O(n^2) queries on
        # exactly the summary path the owner reads.
        n = len(rows)
        gap = (sum(1 for r in rows if r.success) / n
               - sum(r.predicted for r in rows) / n)
        weight = n / (n + SHRINKAGE_K)
        total = sum(
            (_clamp(r.predicted + gap * weight)
             - (1.0 if r.success else 0.0)) ** 2 for r in rows)
        return total / n

    def calibration_gap(self, task: str, model: str) -> float | None:
        """``mean_predicted − empirical``: >0 = overconfident, <0 = under.

        None with no data.
        """
        rows = self.records(task, model)
        if not rows:
            return None
        return (sum(r.predicted for r in rows) / len(rows)
                - sum(1 for r in rows if r.success) / len(rows))

    # ── owner feed ───────────────────────────────────────────────────
    def _slice_stats(self, rows: list[CalibrationRecord]) -> dict[str, Any]:
        """Every per-slice number from rows already in hand (one pass).

        summary()/as_dict() used to call records() ~7x per slice and
        calibrated_brier re-queried per record: quadratic on the
        owner-facing path.  Same numbers, one read."""
        n = len(rows)
        if not n:
            return {"n": 0, "empirical_rate": None, "mean_predicted": None,
                    "brier": None, "calibrated_brier": None,
                    "calibrated_confidence": PRIOR_CONFIDENCE,
                    "calibration_gap": None}
        successes = sum(1 for r in rows if r.success)
        empirical = successes / n
        mean_pred = sum(r.predicted for r in rows) / n
        gap = empirical - mean_pred
        weight = n / (n + SHRINKAGE_K)
        brier = sum((r.predicted - (1.0 if r.success else 0.0)) ** 2
                    for r in rows) / n
        cal_brier = sum((_clamp(r.predicted + gap * weight)
                         - (1.0 if r.success else 0.0)) ** 2
                        for r in rows) / n
        return {
            "n": n,
            "empirical_rate": empirical,
            "mean_predicted": mean_pred,
            "brier": brier,
            "calibrated_brier": cal_brier,
            "calibrated_confidence": (
                (successes + PRIOR_CONFIDENCE * PRIOR_STRENGTH)
                / (n + PRIOR_STRENGTH)),
            "calibration_gap": mean_pred - empirical,
        }

    def _grouped(self) -> dict[tuple[str, str], list[CalibrationRecord]]:
        grouped: dict[tuple[str, str], list[CalibrationRecord]] = {}
        for rec in self.records():
            grouped.setdefault((rec.task, rec.model), []).append(rec)
        return grouped

    def summary(
        self,
        task: str | None = None,
        model: str | None = None,
    ) -> str:
        """Owner-facing calibration report, one line per (task, model).

        Feed to the owner (e.g. in the "/how did I do" review): it
        names which models are overconfident on which tasks and how
        much calibration would have helped.  Empty store → honest
        one-liner, never invented numbers.
        """
        grouped = {(t, m): rows for (t, m), rows in self._grouped().items()
                   if (task is None or t == task)
                   and (model is None or m == model)}
        lines = ["🎯 Confidence calibration"]
        if not grouped:
            lines.append("No calibration data yet — predictions are uncorrected.")
            return "\n".join(lines)
        for (t, m), rows in sorted(grouped.items()):
            st = self._slice_stats(rows)
            n = st["n"]
            empirical = st["empirical_rate"] or 0.0
            mean_pred = st["mean_predicted"] or 0.0
            brier = st["brier"] or 0.0
            cal_brier = st["calibrated_brier"]
            calibrated = st["calibrated_confidence"]
            gap = st["calibration_gap"] or 0.0
            verdict = (
                "overconfident" if gap > 0.05
                else "underconfident" if gap < -0.05
                else "well-calibrated"
            )
            improvement = ""
            if cal_brier is not None and brier > 0:
                improvement = (
                    f", calibrated Brier {cal_brier:.3f}"
                    f" ({(brier - cal_brier) / brier:+.0%} vs raw)")
            lines.append(
                f"• {t or '(any task)'} / {m or '(any model)'} — n={n},"
                f" empirical {empirical:.0%}, mean predicted {mean_pred:.0%},"
                f" {verdict} (gap {gap:+.0%}), Brier {brier:.3f}"
                f"{improvement}; calibrated confidence {calibrated:.2f}"
            )
        return "\n".join(lines)

    def as_dict(self) -> dict[str, Any]:
        """Machine-readable snapshot: one entry per (task, model)."""
        return {f"{t}::{m}": self._slice_stats(rows)
                for (t, m), rows in sorted(self._grouped().items())}
