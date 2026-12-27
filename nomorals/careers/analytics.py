"""Careers pipeline analytics — the measurement department.

The store remembers; this organ measures: funnel conversion (from
the append-only history, so a rejected-after-interview application
still counts as having reached interview), time-in-stage, source
effectiveness, stage aging, attention queues, submission velocity
and outcome rates.  Honesty rules: a rate with no denominator is
``None``, never 0%; nothing is forecast or invented.

Pure functions over application rows (``Application`` objects or
dicts) plus a store convenience wrapper, so the same analytics run
over exports, imports and test fixtures.  Shard-parallel variant
(``analytics_parallel``) splits rows across department lanes and
merges — identical results, no serial bottleneck at scale.
"""

from __future__ import annotations

import csv
import io
import statistics
import time
from typing import Any, Iterable, Sequence

from .store import (
    ACTIVE_STAGES,
    FUNNEL_STAGES,
    STAGES,
    TERMINAL_STAGES,
    Application,
    CareerError,
    CareerStore,
)

__all__ = [
    "pipeline_analytics",
    "analytics_parallel",
    "attention_queue",
    "cohort_analytics",
    "export_rows",
    "export_csv",
    "import_csv",
    "import_rows",
]

_DAY = 86400.0


def _as_app(row: Any) -> Application:
    if isinstance(row, Application):
        return row
    if not isinstance(row, dict): raise CareerError("application row must be an object")
    return Application.from_dict(row)
def _now(now):
    import math
    if now is None: return time.time()
    if isinstance(now,bool) or not isinstance(now,(int,float)) or not math.isfinite(now): raise CareerError("now must be a finite timestamp")
    return float(now)


def _rate(numer: int, denom: int) -> float | None:
    return round(numer / denom, 4) if denom else None


def _stage_durations(app: Application, now: float) -> dict[str, float]:
    """Seconds spent in each stage, from append-only history."""
    out: dict[str, float] = {}
    entries = [(str(h.get("stage")), float(h.get("at") or 0.0))
               for h in app.history if h.get("stage") in STAGES]
    for i, (stage, at) in enumerate(entries):
        end = entries[i + 1][1] if i + 1 < len(entries) else now
        if end >= at > 0:
            out[stage] = out.get(stage, 0.0) + (end - at)
    return out


def pipeline_analytics(rows: Iterable[Any], *,
                       now: float | None = None) -> dict[str, Any]:
    """Full pipeline measurement over application rows."""
    now_f = _now(now)
    apps = [_as_app(r) for r in rows]
    total = len(apps)
    funnel_now = {stage: 0 for stage in STAGES}
    reached = {stage: 0 for stage in FUNNEL_STAGES}
    durations: dict[str, list[float]] = {s: [] for s in STAGES}
    sources: dict[str, dict[str, int]] = {}
    outcomes = {stage: 0 for stage in TERMINAL_STAGES}
    submitted = 0
    for app in apps:
        funnel_now[app.stage] = funnel_now.get(app.stage, 0) + 1
        rank = app.reached_rank()
        for i, stage in enumerate(FUNNEL_STAGES):
            if rank >= i:
                reached[stage] += 1
        if app.reached("applied"):
            submitted += 1
        if app.stage in outcomes:
            outcomes[app.stage] += 1
        for stage, secs in _stage_durations(app, now_f).items():
            durations[stage].append(secs / _DAY)
        src = app.source or "(unspecified)"
        bucket = sources.setdefault(
            src, {"total": 0, "submitted": 0, "interview": 0,
                  "offer": 0, "accepted": 0})
        bucket["total"] += 1
        if app.reached("applied"):
            bucket["submitted"] += 1
        if app.reached("interview"):
            bucket["interview"] += 1
        if app.reached("offer"):
            bucket["offer"] += 1
        if app.stage == "accepted":
            bucket["accepted"] += 1
    conversion = {}
    for prev, nxt in zip(FUNNEL_STAGES, FUNNEL_STAGES[1:]):
        conversion[f"{prev}->{nxt}"] = _rate(reached[nxt], reached[prev])
    time_in_stage = {}
    for stage, days in durations.items():
        if days:
            time_in_stage[stage] = {
                "samples": len(days),
                "median_days": round(statistics.median(days), 3),
                "mean_days": round(statistics.fmean(days), 3),
                "max_days": round(max(days), 3)}
    source_stats = {
        src: {**bucket,
              "interview_rate": _rate(bucket["interview"],
                                      bucket["submitted"]),
              "offer_rate": _rate(bucket["offer"], bucket["submitted"])}
        for src, bucket in sorted(sources.items())}
    closed = sum(outcomes.values())
    # Submission velocity: submitted per week over the trailing
    # 4 weeks (history timestamps of first reaching applied+).
    weekly = [0, 0, 0, 0]
    for app in apps:
        applied_at = next(
            (float(h.get("at") or 0.0) for h in app.history
             if h.get("stage") in FUNNEL_STAGES[1:]), None)
        if applied_at:
            age_weeks = int((now_f - applied_at) // (7 * _DAY))
            if 0 <= age_weeks < 4:
                weekly[3 - age_weeks] += 1
    active = [a for a in apps if a.stage in ACTIVE_STAGES]
    return {
        "total": total,
        "active": len(active),
        "closed": closed,
        "submitted": submitted,
        "funnel_now": funnel_now,
        "reached": reached,
        "conversion": conversion,
        "time_in_stage_days": time_in_stage,
        "sources": source_stats,
        "outcomes": outcomes,
        "acceptance_rate": _rate(outcomes["accepted"], closed),
        "response_rate": _rate(reached["screen"], submitted),
        "interview_rate": _rate(reached["interview"], submitted),
        "offer_rate": _rate(reached["offer"], submitted),
        "submissions_last_4_weeks": weekly,
        "avg_submissions_per_week": round(sum(weekly) / 4, 3),
    }


def analytics_parallel(rows: Sequence[Any], *,
                       now: float | None = None,
                       workers: int | None = None) -> dict[str, Any]:
    """Shard-parallel analytics: identical totals, lanes not serial.

    Rows split into per-lane shards; each shard computes the full
    analytic shape and the additive fields merge.  Rates recompute
    from merged counts and time-in-stage from merged duration
    samples, so every field is exact — identical to serial.
    """
    seq = list(rows)
    if len(seq) < 8:
        out = pipeline_analytics(seq, now=now)
        out["parallel"] = False
        return out
    from .department import parallel_map, resolve_workers

    width = resolve_workers(workers, items=len(seq))
    shards = [seq[i::width] for i in range(width) if seq[i::width]]
    parts = parallel_map(
        lambda shard: pipeline_analytics(shard, now=now), shards,
        workers=width)
    merged = pipeline_analytics([], now=now)
    for key in ("total", "active", "closed", "submitted"):
        merged[key] = sum(p[key] for p in parts)
    for stage in STAGES:
        merged["funnel_now"][stage] = sum(
            p["funnel_now"].get(stage, 0) for p in parts)
    for stage in FUNNEL_STAGES:
        merged["reached"][stage] = sum(
            p["reached"].get(stage, 0) for p in parts)
    for prev, nxt in zip(FUNNEL_STAGES, FUNNEL_STAGES[1:]):
        merged["conversion"][f"{prev}->{nxt}"] = _rate(
            merged["reached"][nxt], merged["reached"][prev])
    for stage in TERMINAL_STAGES:
        merged["outcomes"][stage] = sum(
            p["outcomes"].get(stage, 0) for p in parts)
    merged["acceptance_rate"] = _rate(merged["outcomes"]["accepted"],
                                      merged["closed"])
    merged["response_rate"] = _rate(merged["reached"]["screen"],
                                    merged["submitted"])
    merged["interview_rate"] = _rate(merged["reached"]["interview"],
                                     merged["submitted"])
    merged["offer_rate"] = _rate(merged["reached"]["offer"],
                                 merged["submitted"])
    merged["submissions_last_4_weeks"] = [
        sum(p["submissions_last_4_weeks"][i] for p in parts)
        for i in range(4)]
    merged["avg_submissions_per_week"] = round(
        sum(merged["submissions_last_4_weeks"]) / 4, 3)
    # Sources + time-in-stage merge additively / sample-weighted.
    sources: dict[str, dict[str, int]] = {}
    for part in parts:
        for src, bucket in part["sources"].items():
            acc = sources.setdefault(
                src, {"total": 0, "submitted": 0, "interview": 0,
                      "offer": 0, "accepted": 0})
            for field in acc:
                acc[field] += bucket[field]
    merged["sources"] = {
        src: {**bucket,
              "interview_rate": _rate(bucket["interview"],
                                      bucket["submitted"]),
              "offer_rate": _rate(bucket["offer"], bucket["submitted"])}
        for src, bucket in sorted(sources.items())}
    # Exact time-in-stage: duration samples merge, so median/mean/
    # max are identical to the serial computation (the old merge
    # dropped median_days and approximated the mean).
    now_f = _now(now)
    durations: dict[str, list[float]] = {s: [] for s in STAGES}
    for row in seq:
        app = _as_app(row)
        for stage, secs in _stage_durations(app, now_f).items():
            durations[stage].append(secs / _DAY)
    merged["time_in_stage_days"] = {
        stage: {"samples": len(days),
                "median_days": round(statistics.median(days), 3),
                "mean_days": round(statistics.fmean(days), 3),
                "max_days": round(max(days), 3)}
        for stage, days in durations.items() if days}
    merged["parallel"] = True
    merged["shards"] = len(shards)
    return merged


def attention_queue(store: CareerStore, *,
                    now: float | None = None) -> dict[str, Any]:
    """Overdue / due-soon / stale, most urgent first — the board's
    call-outs as data for tools and briefings."""
    now_f = _now(now)
    overdue = sorted(store.overdue_actions(now=now_f),
                     key=lambda a: a.next_action_due or 0.0)
    due_soon = sorted(store.due_soon_actions(now=now_f),
                      key=lambda a: a.next_action_due or 0.0)
    stale = sorted(store.stale(now=now_f), key=lambda a: a.updated_at)
    def brief(app: Application) -> dict[str, Any]:
        return {"id": app.id, "company": app.company, "role": app.role,
                "stage": app.stage, "next_action": app.next_action,
                "next_action_due": app.next_action_due,
                "updated_at": app.updated_at}
    return {"overdue": [brief(a) for a in overdue],
            "due_soon": [brief(a) for a in due_soon],
            "stale": [brief(a) for a in stale],
            "needs_attention": len(overdue) + len(stale)}


_EXPORT_FIELDS = ("id", "company", "role", "stage", "source", "link",
                  "next_action", "next_action_due", "cv_artifact_id",
                  "created_at", "updated_at")


def export_rows(store: CareerStore) -> list[dict[str, Any]]:
    """Every application as a row, history/notes included (round-trip)."""
    return [{field: getattr(app, field) for field in _EXPORT_FIELDS}
            | {"history": app.history, "notes": app.notes}
            for app in store.list()]


def export_csv(store: CareerStore) -> str:
    """The pipeline as CSV (flat fields; history stays in JSON export)."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(_EXPORT_FIELDS))
    writer.writeheader()
    for row in export_rows(store):
        writer.writerow({f: row.get(f, "") for f in _EXPORT_FIELDS})
    return buf.getvalue()


def import_rows(store: CareerStore, rows: Sequence[dict[str, Any]], *,
                dedupe: bool = True) -> dict[str, Any]:
    """Import application rows; with ``dedupe`` an existing
    company+role (case-insensitive) is skipped and named, never
    silently duplicated or merged."""
    if not isinstance(dedupe,bool): raise CareerError("dedupe must be a boolean")
    if not isinstance(rows,(list,tuple)): raise CareerError("rows must be a list")
    existing = {(a.company.casefold(), a.role.casefold())
                for a in store.list()} if dedupe else set()
    to_add, skipped = [], []
    for row in rows or []:
        if not isinstance(row,dict): raise CareerError("row must be an object")
        _c=row.get("company") or ""; _r=row.get("role") or ""
        if not isinstance(_c,str) or not isinstance(_r,str): raise CareerError("company and role must be strings")
        key = (_c.casefold(), _r.casefold())
        if dedupe and key in existing:
            skipped.append({"company": row.get("company"),
                            "role": row.get("role"),
                            "reason": "already in pipeline"})
            continue
        existing.add(key)
        to_add.append(row)
    result = store.add_many(to_add)
    result["skipped_duplicates"] = skipped
    return result


def cohort_analytics(rows: Iterable[Any], *,
                     now: float | None = None) -> dict[str, Any]:
    """Monthly cohorts: applications filed per month and how far
    each cohort got (submitted/interview/offer/accepted rates).

    The trend view the funnel snapshot cannot give: is this
    month's pipeline converting better than last month's?
    """
    cohorts: dict[str, dict[str, int]] = {}
    for row in rows or []:
        app = _as_app(row)
        stamp = app.created_at or app.stage_since()
        if not stamp:
            key = "(undated)"
        else:
            key = time.strftime("%Y-%m", time.gmtime(stamp))
        bucket = cohorts.setdefault(
            key, {"total": 0, "submitted": 0, "interview": 0,
                  "offer": 0, "accepted": 0, "closed": 0})
        bucket["total"] += 1
        if app.reached("applied"):
            bucket["submitted"] += 1
        if app.reached("interview"):
            bucket["interview"] += 1
        if app.reached("offer"):
            bucket["offer"] += 1
        if app.stage == "accepted":
            bucket["accepted"] += 1
        if app.closed:
            bucket["closed"] += 1
    return {"cohorts": {
        key: {**bucket,
              "interview_rate": _rate(bucket["interview"],
                                      bucket["submitted"]),
              "offer_rate": _rate(bucket["offer"],
                                  bucket["submitted"])}
        for key, bucket in sorted(cohorts.items())}}


def import_csv(store: CareerStore, text: str, *,
               dedupe: bool = True) -> dict[str, Any]:
    """Import the CSV shape ``export_csv`` writes (round-trip pair).

    Numeric fields coerce; blank rows skip; dedupe and per-row
    isolation ride ``import_rows``.
    """
    if not isinstance(text,str): raise CareerError("csv must be a string")
    if not isinstance(dedupe,bool): raise CareerError("dedupe must be a boolean")
    reader = csv.DictReader(io.StringIO(text))
    rows: list[dict[str, Any]] = []
    for raw in reader:
        if not raw or not any((v or "").strip() for v in raw.values()
                              if isinstance(v, str)):
            continue
        row: dict[str, Any] = {}
        for field in _EXPORT_FIELDS:
            value = raw.get(field)
            if value is None or value == "":
                continue
            if field in ("next_action_due", "created_at", "updated_at"):
                try:
                    row[field] = float(value)
                except ValueError:
                    raise CareerError(f"csv {field} must be a number") from None
                continue
            row[field] = value
        rows.append(row)
    return import_rows(store, rows, dedupe=dedupe)
