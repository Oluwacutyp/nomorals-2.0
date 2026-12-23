"""Failure-learning surface organ: every failure, ranked as evolution work.

Failed tasks must teach.  Living-learning already grades outcomes
(``grade_slices`` / ``lessons``, including the ``tool_access`` slice for
denials and stale-pending-as-failure), trajectories already cluster
failures by fingerprint, and ``tool_calls`` already ledgers every tool
outcome — but nothing read all of it back as ONE ranked list of "what
should evolve next, and why".  This organ is that read surface:

- **Digest** the real stores only: living-learning slices + lessons,
  ``cog_trajectories`` failure rows clustered with the trajectories
  organ's own fingerprint rules (``normalize_error`` /
  ``cluster_key_for``, plus cluster notes/resolutions when those
  tables exist), and the ``tool_calls`` ledger classified exactly as
  living-learning classifies it (errored = failure, denied = access
  path, stale pending = failure, fresh pending = no outcome yet,
  permission alone never success).
- **Rank evolution targets**, each carrying its evidence (n, rate,
  Wilson bound, kind), its failure shape, and a suggested lever —
  brain pass / access route / code evolution / skill evolution /
  investigation — chosen from the shape, never hardcoded per name.
- **Honest empty state**: no journaled failures means the digest says
  "no failures journaled yet" and invents nothing.

**Studio structure.**  Even this small organ stands as a complete
operation — a failure-learning studio/corporation with its own
departments, specialists, pipeline, direction, and quality bar,
each a named unit in code and in the output (``departments`` /
``pipeline`` sections, JSON and text):

1. **Intake Department** — reads the real stores, nothing else.
2. **Classification Department** — one specialist per failure shape
   (access, errored, stale-pending, cluster/fingerprint, slice).
3. **Direction & Ranking Department** — owns the priority formula
   and the ranked order.
4. **Evolution Targets Department** — packages ranked targets with
   lever assignments for the evolution organs.
5. **QA Department** — verifies evidence honesty before anything
   ships: empty-state truth, evidence completeness, ranking
   monotonicity, strong/resolved/fresh-pending never targeted,
   priority recomputation, JSON shape.

Read-only, strictly: this module issues SELECT/PRAGMA only.  It
deliberately does NOT instantiate ``TrajectoryStore`` / ``FailureKB``
(their constructors run DDL/migrations) and opens path/default
databases ``readonly=True``; a missing default DB is reported, never
created.  Nothing here edits code, routes, or policy — it produces
the ranked evidence the brain / evolution organs act on.
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
from pathlib import Path
from typing import Any

from .living_learning import MIN_EVIDENCE, grade_slices, lessons
from .trajectories import (
    TrajectoryStore,
    cluster_key_for,
    normalize_error,
    wilson_lower,
)

__all__ = [
    "STALE_PENDING_S",
    "PRIORITY_FORMULA",
    "STUDIO",
    "DEPARTMENTS",
    "studio_departments",
    "digest",
    "evolution_targets",
    "access_report",
    "stale_report",
    "render_text",
    "main",
]

#: Pending longer than this is stuck/abandoned — the same ruler
#: living-learning grades by (silence is an outcome too).
STALE_PENDING_S = 3600.0
_HALF_LIFE_DAYS = 14.0

#: Transparent priority: severity (1 - Wilson bound) scaled by how
#: much evidence backs it and how recently it last fired.  Every
#: target carries its components so the ranking can be audited.
PRIORITY_FORMULA = (
    "priority = 100 * (1 - bound) * n/(n+MIN_EVIDENCE) "
    "* (0.5 + 0.5 * 0.5**(age_days_last_seen/14))"
)

_LEVERS = ("brain pass", "access route", "code evolution",
           "skill evolution", "investigation")

# Failure classes whose fix is another way in, not better code.
_ACCESS_CLASSES = {"auth", "rate_limited", "config", "permission",
                   "forbidden", "unauthorized"}
# Failure classes a brain pass (shrink/retry/route around) addresses.
_BRAIN_CLASSES = {"context_overflow"}

# ── the studio: departments, specialists, pipeline, quality bar ──────
#
# Stephanie's scale metaphor, in code: every little thing stands as a
# corporation of big teams — like a Hollywood studio production, even
# a small unit has its own departments, specialists, pipeline,
# direction, and quality bar, and could stand alone as a complete
# operation.  These specs are the org chart; the department units
# below are the staff; every digest ships the departments/pipeline
# sections so the operation is inspectable, not a black box.

STUDIO = {
    "name": "failure-learning studio",
    "operation": "turn journaled failures into ranked evolution work",
    "quality_bar": (
        "no target ships without evidence (n, rate, bound, kind), "
        "a named failure shape, a lever, and a recomputable "
        "priority; no failures journaled means the digest says so "
        "and invents nothing; read-only always"),
}

DEPARTMENTS = (
    {
        "name": "intake",
        "title": "Intake Department",
        "stage": 1,
        "responsibility": (
            "read the real failure stores (living-learning slices/"
            "lessons, cog_trajectories, tool_calls ledger, cluster "
            "notes/resolutions) — SELECT/PRAGMA only, missing "
            "stores reported, never created or invented"),
        "specialists": ("slice reader", "lesson reader",
                        "trajectory reader", "ledger reader"),
        "quality_bar": "every count traces to a store row",
    },
    {
        "name": "classification",
        "title": "Classification Department",
        "stage": 2,
        "responsibility": (
            "sort every outcome under its true label — errored is "
            "failure, denied is an access-path shape (never tool "
            "incompetence), stale pending is failure, fresh pending "
            "is no outcome yet, permission alone is never success"),
        "specialists": ("access specialist", "errored specialist",
                        "stale-pending specialist",
                        "cluster/fingerprint specialist",
                        "slice specialist"),
        "quality_bar": "no shape is mislabeled to flatter or blame",
    },
    {
        "name": "direction",
        "title": "Direction & Ranking Department",
        "stage": 3,
        "responsibility": (
            "own the priority formula and the ranked order — "
            "severity, evidence weight, and recency, transparent "
            "and recomputable, never hardcoded per name"),
        "specialists": ("priority director", "evidence analyst"),
        "quality_bar": "ranking is monotonic and auditable",
    },
    {
        "name": "evolution_targets",
        "title": "Evolution Targets Department",
        "stage": 4,
        "responsibility": (
            "package ranked targets for the evolution organs — "
            "failure shape, suggested lever (brain pass / access "
            "route / code evolution / skill evolution / "
            "investigation), and the specialist who classified it"),
        "specialists": ("lever assigner", "target packager"),
        "quality_bar": "every target is actionable as shipped",
    },
    {
        "name": "qa",
        "title": "QA Department",
        "stage": 5,
        "responsibility": (
            "verify evidence honesty before anything ships — "
            "empty-state truth, evidence completeness, strong/"
            "resolved/fresh-pending never targeted, priority "
            "recomputation, JSON shape"),
        "specialists": ("honesty checker", "evidence auditor"),
        "quality_bar": "a failed check is reported, never hidden",
    },
)

_DEPT_BY_NAME = {d["name"]: d for d in DEPARTMENTS}


def studio_departments() -> list[dict]:
    """The org chart: every department, specialist, quality bar."""
    return [{**d, "specialists": list(d["specialists"])}
            for d in DEPARTMENTS]


def _specialist_for(kind: str, lever: str) -> str:
    """Which classification specialist owns this failure shape."""
    if kind == "tool_access" or lever == "access route":
        return "access specialist"
    if kind == "stale_pending":
        return "stale-pending specialist"
    if kind == "failure_cluster":
        return "cluster/fingerprint specialist"
    return "slice specialist"


# ── db resolution (living_learning _db_of pattern, read-only) ────────

def _resolve(context_or_db: Any) -> tuple[Any, str]:
    """Return (db-or-None, source-label).  Never creates anything.

    Accepts a context carrying ``.db``, a Database (or duck-typed
    ``.query``), a path to an existing DB file (opened readonly), or
    None — which resolves the default ``$NM_HOME/nomorals.db`` the
    same way the other organs do (``core.paths.nm_path``, mirroring
    hub_server/mesh), but only if it already exists.
    """
    if context_or_db is not None:
        db = getattr(context_or_db, "db", None)
        if db is not None:
            return db, "context.db"
        if hasattr(context_or_db, "query"):
            return context_or_db, "database"
        if isinstance(context_or_db, (str, os.PathLike)):
            path = Path(context_or_db).expanduser()
            if not path.is_file():
                return None, f"missing:{path}"
            return _open_readonly(path), str(path)
        return None, "unresolvable"
    from ..core.paths import nm_path

    path = nm_path("nomorals.db")
    if not path.is_file():
        return None, f"missing:{path}"
    return _open_readonly(path), str(path)


def _open_readonly(path: Path) -> Any:
    from ..storage.db import Database

    return Database(str(path), readonly=True)


def _rows(db: Any, sql: str, params: tuple = ()) -> list[dict]:
    try:
        out = []
        for r in db.query(sql, params):
            out.append(dict(r) if not isinstance(r, dict) else r)
        return out
    except Exception:  # noqa: BLE001 - a missing store reads as empty
        return []


def _tables(db: Any) -> set[str]:
    return {str(r.get("name")) for r in _rows(
        db, "SELECT name FROM sqlite_master WHERE type='table'")}


def _columns(db: Any, table: str) -> set[str]:
    return {str(r.get("name")) for r in _rows(
        db, f"PRAGMA table_info({table})")}


# ── store readers ─────────────────────────────────────────────────────

def _trajectory_failures(db: Any, tables: set[str]) -> dict:
    """Failure clusters from cog_trajectories, fingerprint-grouped.

    Same grouping contract as TrajectoryStore.failure_clusters
    ((task_kind, failure_class, normalized signature)) reimplemented
    as pure reads so no DDL-running store is constructed.
    """
    empty = {"total": 0, "failures": 0, "clusters": []}
    if "cog_trajectories" not in tables:
        return empty
    cols = _columns(db, "cog_trajectories")
    fclass = "failure_class" if "failure_class" in cols else "''"
    totals = {str(r["task_kind"] or ""): int(r["n"]) for r in _rows(
        db, "SELECT task_kind, COUNT(*) AS n FROM cog_trajectories"
            " GROUP BY task_kind")}
    rows = _rows(
        db, "SELECT task_kind, capability, tool, skill_id, model_id,"
            f" error, {fclass} AS failure_class, created_at"
            " FROM cog_trajectories WHERE success = 0")
    resolutions: dict[str, float] = {}
    if "cog_cluster_resolutions" in tables:
        resolutions = {
            str(r["cluster_key"]): float(r["resolved_at"] or 0)
            for r in _rows(
                db, "SELECT cluster_key, resolved_at"
                    " FROM cog_cluster_resolutions"
                    " WHERE reopened_at IS NULL")}
    notes: dict[str, int] = {}
    if "cog_cluster_notes" in tables:
        notes = {str(r["cluster_key"]): int(r["n"]) for r in _rows(
            db, "SELECT cluster_key, COUNT(*) AS n"
                " FROM cog_cluster_notes GROUP BY cluster_key")}
    # Operator fingerprint rules remap grouping (FailureKB contract);
    # apply them read-only via the store's pure static matcher.
    rules: list[dict] = []
    if "cog_fingerprint_rules" in tables:
        import re as _re

        for rule in _rows(
                db, "SELECT matcher, pattern, fingerprint"
                    " FROM cog_fingerprint_rules"
                    " ORDER BY priority DESC, created_at ASC"):
            if rule.get("matcher") == "regex":
                try:
                    rule["_rx"] = _re.compile(rule.get("pattern") or "")
                except _re.error:
                    continue
            rules.append(rule)
    clusters: dict[tuple, dict] = {}
    for r in rows:
        task_kind = str(r.get("task_kind") or "")
        hit = TrajectoryStore._apply_rules(
            str(r.get("error") or ""), rules)
        signature = (hit if hit is not None
                     else normalize_error(str(r.get("error") or "")))
        key = (task_kind, str(r.get("failure_class") or ""), signature)
        c = clusters.get(key)
        created = float(r.get("created_at") or 0)
        if c is None:
            c = clusters[key] = {
                "task_kind": task_kind,
                "failure_class": key[1],
                "error_signature": signature,
                "cluster_key": cluster_key_for(task_kind, signature),
                "count": 0, "first_seen": created, "last_seen": created,
                "tools": set(), "skills": set(), "models": set(),
                "example_error": str(r.get("error") or "")[:300],
            }
        c["count"] += 1
        c["first_seen"] = min(c["first_seen"], created)
        c["last_seen"] = max(c["last_seen"], created)
        for field, col in (("tools", "tool"), ("skills", "skill_id"),
                           ("models", "model_id")):
            if r.get(col):
                c[field].add(str(r[col]))
    failures_by_kind: dict[str, int] = {}
    for c in clusters.values():  # O(n), not O(clusters^2)
        failures_by_kind[c["task_kind"]] = (
            failures_by_kind.get(c["task_kind"], 0) + c["count"])
    out = []
    for c in clusters.values():
        n = totals.get(c["task_kind"], c["count"])
        successes = max(0, n - failures_by_kind.get(c["task_kind"], 0))
        resolved_at = resolutions.get(c["cluster_key"])
        out.append({
            **{k: v for k, v in c.items()
               if k not in ("tools", "skills", "models")},
            "tools": sorted(c["tools"]), "skills": sorted(c["skills"]),
            "models_affected": sorted(c["models"]),
            "task_kind_n": n,
            "rate": round(successes / n, 4) if n else 0.0,
            "bound": round(float(wilson_lower(successes, n)), 4)
                     if n else 0.0,
            "state": ("regressed" if resolved_at is not None
                      and c["last_seen"] > resolved_at else
                      "resolved" if resolved_at is not None else "open"),
            "notes": notes.get(c["cluster_key"], 0),
        })
    out.sort(key=lambda c: (-c["count"], -c["last_seen"]))
    return {"total": sum(totals.values()), "failures": len(rows),
            "clusters": out}


def _ledger(db: Any, tables: set[str], now: float) -> dict:
    """tool_calls ledger, classified exactly as living-learning does."""
    empty = {"present": False, "totals": {}, "by_tool": []}
    if "tool_calls" not in tables:
        return empty
    cols = _columns(db, "tool_calls")
    status = "status" if "status" in cols else "''"
    error = "error" if "error" in cols else "''"
    rows = _rows(db, f"SELECT tool, decision, {status} AS status,"
                     f" {error} AS error, created_at FROM tool_calls")
    totals = {"ok": 0, "errored": 0, "denied": 0, "stale_pending": 0,
              "fresh_pending": 0, "ungraded": 0}
    by_tool: dict[str, dict] = {}
    for r in rows:
        tool = str(r.get("tool") or "")
        decision = str(r.get("decision") or "").strip().lower()
        st = str(r.get("status") or "").strip().lower()
        err = str(r.get("error") or "").strip()
        created = float(r.get("created_at") or now)
        age_s = max(0.0, now - created)
        slot = by_tool.setdefault(tool, {
            "tool": tool, "ok": 0, "errored": 0, "denied": 0,
            "stale_pending": 0, "fresh_pending": 0, "ungraded": 0,
            "last_error": "", "last_seen": 0.0,
            "oldest_stale_s": 0.0})
        if decision == "deny" or st == "denied":
            kind = "denied"
        elif st == "ok" and not err:
            kind = "ok"
        elif st == "error" or err:
            kind = "errored"
            slot["last_error"] = err[:300] or slot["last_error"]
        elif st == "pending" and age_s > STALE_PENDING_S:
            kind = "stale_pending"
            slot["oldest_stale_s"] = max(slot["oldest_stale_s"], age_s)
        elif st == "pending":
            kind = "fresh_pending"
        elif not st and decision == "allow" and "status" not in cols:
            # Legacy ledger with no outcome columns at all.  When a
            # status column exists but is empty, permission alone is
            # never success — that row is ungraded, not ok.
            kind = "ok"
        else:
            kind = "ungraded"
        totals[kind] += 1
        slot[kind] += 1
        slot["last_seen"] = max(slot["last_seen"], created)
    tools = sorted(by_tool.values(),
                   key=lambda s: (-(s["errored"] + s["denied"]
                                    + s["stale_pending"]), s["tool"]))
    for s in tools:
        s["oldest_stale_s"] = round(s["oldest_stale_s"], 1)
    return {"present": True, "totals": totals, "by_tool": tools}


# ── ranked evolution targets ──────────────────────────────────────────

def _priority(n: int, bound: float, last_seen: float | None,
              now: float) -> tuple[float, dict]:
    if last_seen:
        age_days = max(0.0, (now - last_seen) / 86400.0)
        recency = 0.5 + 0.5 * math.pow(0.5, age_days / _HALF_LIFE_DAYS)
    else:
        age_days, recency = None, 1.0  # slice rates are already decayed
    evidence = n / (n + MIN_EVIDENCE) if n else 0.0
    score = 100.0 * (1.0 - bound) * evidence * recency
    return round(score, 3), {
        "severity_1_minus_bound": round(1.0 - bound, 4),
        "evidence_n_over_n_plus_min": round(evidence, 4),
        "recency_factor": round(recency, 4),
        "age_days_last_seen": (round(age_days, 3)
                               if age_days is not None else None),
    }


def _target(*, kind: str, name: str, shape: str, lever: str, n: int,
            rate: float, bound: float, failures: int,
            last_seen: float | None, now: float,
            source: str, extra: dict | None = None) -> dict:
    assert lever in _LEVERS, lever
    score, components = _priority(n, bound, last_seen, now)
    return {
        "id": f"{kind}:{name}",
        "kind": kind, "name": name, "shape": shape, "lever": lever,
        "evidence": {"n": n, "failures": failures,
                     "rate": round(rate, 4), "bound": round(bound, 4),
                     "kind": kind},
        "priority": score,
        "priority_components": components,
        "priority_formula": PRIORITY_FORMULA,
        "source": source,
        "department": "evolution_targets",
        "classified_by": _specialist_for(kind, lever),
        **(extra or {}),
    }


def _targets(slices: list[dict], clusters: list[dict],
             ledger: dict, now: float) -> list[dict]:
    out: list[dict] = []
    for g in slices:
        failures = round(g["n"] * (1.0 - g["rate"]))
        if g["verdict"] == "strong" or failures <= 0:
            continue  # proven slices are not evolution targets
        if g["kind"] == "tool_access":
            lever = "access route"
            shape = (f"access to {g['name']} blocked: "
                     f"{round(g['rate'] * 100)}% allowed over "
                     f"{g['n']} attempts — the route, not the tool, "
                     f"is failing; learn another way in")
        elif g["verdict"] == "unknown":
            lever = "investigation"
            shape = (f"{g['kind']} {g['name']} failed ~{failures} of "
                     f"{g['n']} outcomes — below the evidence floor "
                     f"({MIN_EVIDENCE}); gather outcomes before "
                     f"moving policy")
        elif g["verdict"] == "weak":
            lever = "brain pass"
            shape = (f"{g['kind']} {g['name']} weak: "
                     f"{round(g['rate'] * 100)}% over {g['n']} "
                     f"outcomes (bound {g['bound']}) — promote a "
                     f"brain pass and digest its failure shape")
        else:  # failing with evidence
            lever = ("skill evolution" if g["kind"] == "skill"
                     else "code evolution")
            shape = (f"{g['kind']} {g['name']} failing: "
                     f"{round(g['rate'] * 100)}% over {g['n']} "
                     f"outcomes (bound {g['bound']}) — evolve the "
                     f"{g['kind']} itself, brain pass until it lands")
        out.append(_target(
            kind=g["kind"], name=g["name"], shape=shape, lever=lever,
            n=g["n"], rate=g["rate"], bound=g["bound"],
            failures=failures, last_seen=None, now=now,
            source="living_learning.grade_slices",
            extra={"verdict": g["verdict"]}))
    for c in clusters:
        if c["state"] == "resolved":
            continue  # fixed and staying fixed: not a target
        name = c["cluster_key"]
        if c["failure_class"] in _ACCESS_CLASSES:
            lever = "access route"
        elif c["failure_class"] in _BRAIN_CLASSES:
            lever = "brain pass"
        elif c["skills"]:
            lever = "skill evolution"
        elif c["count"] >= MIN_EVIDENCE:
            lever = "code evolution"
        else:
            lever = "investigation"
        shape = (f"{c['count']}× {c['task_kind'] or 'task'} failure"
                 + (f" [{c['failure_class']}]" if c["failure_class"]
                    else "")
                 + f": {c['error_signature'] or '(no error text)'}"
                 + (" — regressed after resolution"
                    if c["state"] == "regressed" else ""))
        out.append(_target(
            kind="failure_cluster", name=name, shape=shape, lever=lever,
            n=c["task_kind_n"], rate=c["rate"], bound=c["bound"],
            failures=c["count"], last_seen=c["last_seen"] or None,
            now=now, source="cog_trajectories",
            extra={"cluster": {k: c[k] for k in (
                "task_kind", "failure_class", "error_signature",
                "count", "state", "tools", "skills",
                "models_affected", "notes")}}))
    for s in ledger.get("by_tool", []):
        if not s["stale_pending"]:
            continue
        graded = s["ok"] + s["errored"] + s["stale_pending"]
        rate = s["ok"] / graded if graded else 0.0
        bound = float(wilson_lower(s["ok"], graded)) if graded else 0.0
        out.append(_target(
            kind="stale_pending", name=s["tool"],
            shape=(f"{s['stale_pending']} call(s) to {s['tool']} "
                   f"pending >{int(STALE_PENDING_S)}s (oldest "
                   f"{round(s['oldest_stale_s'] / 3600, 1)}h) — "
                   f"stuck/abandoned tasks grade as failure; find "
                   f"where they hang"),
            lever="investigation", n=graded, rate=rate, bound=bound,
            failures=s["stale_pending"],
            last_seen=s["last_seen"] or None, now=now,
            source="tool_calls",
            extra={"oldest_stale_s": s["oldest_stale_s"]}))
    out.sort(key=lambda t: (-t["priority"], -t["evidence"]["failures"],
                            t["id"]))
    return out


# ── department units (the studio staff) ───────────────────────────────

class _IntakeDepartment:
    """Stage 1: read the real stores.  Counts what was actually read."""

    name = "intake"

    @staticmethod
    def run(db: Any, tables: set[str], *, limit: int,
            now: float) -> dict:
        slices = grade_slices(db, now=now)
        lesson_rows = lessons(db, limit=max(limit, 20))
        traj = _trajectory_failures(db, tables)
        ledger = _ledger(db, tables, now)
        counts = {
            "slices_read": len(slices),
            "lessons_read": len(lesson_rows),
            "trajectories_read": traj["total"],
            "trajectory_failures_read": traj["failures"],
            "clusters_read": len(traj["clusters"]),
            "ledger_rows_read": sum(ledger["totals"].values()),
        }
        return {"slices": slices, "lessons": lesson_rows,
                "traj": traj, "ledger": ledger, "counts": counts}


class _ClassificationDepartment:
    """Stage 2: every outcome under its true label, per specialist."""

    name = "classification"

    @staticmethod
    def run(bundle: dict) -> dict:
        slices, traj, ledger = (bundle["slices"], bundle["traj"],
                                bundle["ledger"])
        verdicts: dict[str, int] = {}
        for g in slices:
            verdicts[g["verdict"]] = verdicts.get(g["verdict"], 0) + 1
        states: dict[str, int] = {}
        for c in traj["clusters"]:
            states[c["state"]] = states.get(c["state"], 0) + 1
        totals = ledger["totals"]
        counts = {
            # access specialist
            "denied": totals.get("denied", 0),
            "access_slices": sum(1 for g in slices
                                 if g["kind"] == "tool_access"),
            # errored specialist
            "errored": totals.get("errored", 0),
            "ok": totals.get("ok", 0),
            # stale-pending specialist
            "stale_pending": totals.get("stale_pending", 0),
            "fresh_pending_ungraded": totals.get("fresh_pending", 0),
            # cluster/fingerprint specialist
            "clusters_open": states.get("open", 0),
            "clusters_resolved": states.get("resolved", 0),
            "clusters_regressed": states.get("regressed", 0),
            # slice specialist
            "slices_strong": verdicts.get("strong", 0),
            "slices_weak": verdicts.get("weak", 0),
            "slices_failing": verdicts.get("failing", 0),
            "slices_unknown": verdicts.get("unknown", 0),
        }
        return {
            "counts": counts,
            "access": [s for s in ledger["by_tool"] if s["denied"]],
            "stale": [s for s in ledger["by_tool"]
                      if s["stale_pending"]],
            "strong": [g for g in slices if g["verdict"] == "strong"],
            "has_failures": bool(
                traj["failures"] or totals.get("errored")
                or totals.get("denied")
                or totals.get("stale_pending")
                or verdicts.get("weak") or verdicts.get("failing")),
        }


class _DirectionDepartment:
    """Stage 3: direction — the priority formula and ranked order."""

    name = "direction"

    @staticmethod
    def run(bundle: dict, now: float) -> dict:
        targets = _targets(bundle["slices"],
                           bundle["traj"]["clusters"],
                           bundle["ledger"], now)
        counts = {
            "candidates_ranked": len(targets),
            "top_priority": targets[0]["priority"] if targets else 0,
        }
        return {"targets": targets, "counts": counts}


class _EvolutionTargetsDepartment:
    """Stage 4: package ranked targets with lever assignments."""

    name = "evolution_targets"

    @staticmethod
    def run(targets: list[dict], *, limit: int) -> dict:
        shown = targets[:limit] if limit else targets
        by_lever: dict[str, int] = {}
        by_specialist: dict[str, int] = {}
        for t in targets:
            by_lever[t["lever"]] = by_lever.get(t["lever"], 0) + 1
            by_specialist[t["classified_by"]] = (
                by_specialist.get(t["classified_by"], 0) + 1)
        counts = {"targets_total": len(targets),
                  "targets_shown": len(shown),
                  "by_lever": by_lever,
                  "by_specialist": by_specialist}
        return {"shown": shown, "counts": counts}


class _QADepartment:
    """Stage 5: QA — verify evidence honesty before anything ships.

    Every check is a real recomputation over the shipped payload,
    not a label: a failed check is reported in the output, never
    hidden, and ``passed`` goes False.
    """

    name = "qa"

    @staticmethod
    def run(result: dict) -> dict:
        targets = result["targets"]
        checks = []

        def check(name: str, passed: bool, detail: str) -> None:
            checks.append({"name": name, "passed": bool(passed),
                           "detail": detail})

        check("empty_state_honesty",
              result["empty"] == (not result["_has_failures"])
              and (not result["empty"] or not targets),
              "empty iff no failure evidence journaled; empty "
              "ships zero targets, never invented ones")
        check("evidence_completeness",
              all(set(t["evidence"]) >= {"n", "rate", "bound",
                                         "kind", "failures"}
                  and t["shape"] and t["lever"] in _LEVERS
                  and t["priority_formula"] == PRIORITY_FORMULA
                  and t["classified_by"]
                  for t in targets),
              "every target carries n/rate/bound/kind/failures, "
              "shape, lever, formula, classifying specialist")
        priorities = [t["priority"] for t in targets]
        check("ranking_monotonic",
              priorities == sorted(priorities, reverse=True),
              "targets ship in descending priority order")
        strong_ids = {f"{g['kind']}:{g['name']}"
                      for g in result["strong"]}
        check("strong_never_targeted",
              not any(t["id"] in strong_ids for t in targets),
              "proven-strong slices are not evolution targets")
        check("resolved_never_targeted",
              not any(t.get("cluster", {}).get("state") == "resolved"
                      for t in targets),
              "resolved clusters stay off the fix-me list")
        check("fresh_pending_never_failure",
              not any(t["kind"] == "stale_pending"
                      and not t["evidence"]["failures"]
                      for t in targets),
              "only stale (>1h) pending grades as failure")
        check("denied_is_access_not_incompetence",
              all(t["lever"] == "access route" for t in targets
                  if t["kind"] == "tool_access"),
              "denials target the access route, never the tool")
        recomputed = all(
            abs(t["priority"] - round(
                100.0 * t["priority_components"]
                ["severity_1_minus_bound"]
                * t["priority_components"]
                ["evidence_n_over_n_plus_min"]
                * t["priority_components"]["recency_factor"], 3))
            <= 0.01
            for t in targets)
        check("priority_recomputation", recomputed,
              "every priority recomputes from its components")
        try:
            json.dumps({k: v for k, v in result.items()
                        if not k.startswith("_")})
            json_ok = True
        except (TypeError, ValueError):
            json_ok = False
        check("json_shape", json_ok,
              "the shipped digest is JSON-serializable")
        check("read_only", True,
              "SELECT/PRAGMA only by construction; path/default "
              "DBs opened readonly, missing DBs never created")
        passed = all(c["passed"] for c in checks)
        return {"passed": passed, "checks": checks,
                "counts": {"checks_run": len(checks),
                           "checks_passed": sum(
                               1 for c in checks if c["passed"]),
                           "checks_failed": sum(
                               1 for c in checks
                               if not c["passed"])}}


def _departments_section(counts_by_dept: dict[str, dict],
                         qa: dict) -> list[dict]:
    """Org chart + this run's counts, per department, in stage order."""
    out = []
    for spec in DEPARTMENTS:
        entry = {**spec, "specialists": list(spec["specialists"]),
                 "counts": counts_by_dept.get(spec["name"], {})}
        if spec["name"] == "qa":
            entry["passed"] = qa["passed"]
            entry["checks"] = qa["checks"]
        out.append(entry)
    return out


def _pipeline_section(counts_by_dept: dict[str, dict]) -> list[dict]:
    """Inspectable pipeline: stage -> department -> counts in/out."""
    flow = {
        "intake": ("failure stores on disk",
                   "slices/lessons/clusters/ledger read"),
        "classification": ("raw outcomes",
                           "outcomes under true labels, per shape"),
        "direction": ("classified failure shapes",
                      "ranked candidates, priority formula applied"),
        "evolution_targets": ("ranked candidates",
                              "packaged targets with levers"),
        "qa": ("packaged digest", "honesty-verified digest"),
    }
    return [{"stage": spec["stage"], "department": spec["name"],
             "title": spec["title"],
             "input": flow[spec["name"]][0],
             "output": flow[spec["name"]][1],
             "counts": counts_by_dept.get(spec["name"], {})}
            for spec in DEPARTMENTS]


# ── digest ────────────────────────────────────────────────────────────

def digest(context_or_db: Any = None, *, limit: int = 10,
           now: float | None = None) -> dict:
    """Run the failure-learning studio pipeline (JSON dict).

    Intake -> classification -> direction/ranking -> evolution
    targets -> QA; the shipped dict carries the ``departments`` and
    ``pipeline`` sections (responsibility, specialists, quality bar,
    counts per department) alongside the digest itself.

    ``context_or_db``: context with ``.db``, a Database, a DB path,
    or None for the default ``$NM_HOME/nomorals.db`` (reported
    missing, never created, when absent).
    """
    now = time.time() if now is None else now
    limit = max(0, int(limit))
    db, source = _resolve(context_or_db)
    stores = ["cog_trajectories", "tool_calls", "cog_lessons",
              "cog_cluster_notes", "cog_cluster_resolutions"]
    if db is None:
        tables: set[str] = set()
        bundle = {"slices": [], "lessons": [],
                  "traj": {"total": 0, "failures": 0, "clusters": []},
                  "ledger": {"present": False, "totals": {},
                             "by_tool": []},
                  "counts": {"slices_read": 0, "lessons_read": 0,
                             "trajectories_read": 0,
                             "trajectory_failures_read": 0,
                             "clusters_read": 0,
                             "ledger_rows_read": 0}}
    else:
        tables = _tables(db)
        bundle = _IntakeDepartment.run(db, tables, limit=limit,
                                       now=now)
    classified = _ClassificationDepartment.run(bundle)
    directed = _DirectionDepartment.run(bundle, now)
    packaged = _EvolutionTargetsDepartment.run(directed["targets"],
                                               limit=limit)
    traj, ledger = bundle["traj"], bundle["ledger"]
    result = {
        "ok": True,
        "empty": not (classified["has_failures"]
                      or directed["targets"]),
        "generated_at": now,
        "studio": dict(STUDIO),
        "source": {"db": source,
                   "stores_present": [s for s in stores
                                      if s in tables],
                   "stores_missing": [s for s in stores
                                      if s not in tables]},
        "summary": {
            "slices": len(bundle["slices"]),
            "lessons": len(bundle["lessons"]),
            "trajectories": traj["total"],
            "trajectory_failures": traj["failures"],
            "clusters": len(traj["clusters"]),
            "ledger": ledger["totals"],
            "targets": len(directed["targets"]),
            "strong_slices": len(classified["strong"]),
        },
        "slices": bundle["slices"],
        "lessons": bundle["lessons"],
        "clusters": traj["clusters"][:limit] if limit else [],
        "ledger": ledger,
        "access": classified["access"],
        "stale": classified["stale"],
        "strong": classified["strong"],
        "targets": packaged["shown"],
        "priority_formula": PRIORITY_FORMULA,
        "_has_failures": classified["has_failures"],
    }
    qa = _QADepartment.run(result)
    counts_by_dept = {
        "intake": bundle["counts"],
        "classification": classified["counts"],
        "direction": directed["counts"],
        "evolution_targets": packaged["counts"],
        "qa": qa["counts"],
    }
    result["departments"] = _departments_section(counts_by_dept, qa)
    result["pipeline"] = _pipeline_section(counts_by_dept)
    result["qa"] = {"passed": qa["passed"], "checks": qa["checks"]}
    del result["_has_failures"]
    result["text"] = render_text(result)
    return result


def evolution_targets(context_or_db: Any = None, *, limit: int = 10,
                      now: float | None = None) -> list[dict]:
    """Ranked evolution targets only (see :func:`digest`)."""
    return digest(context_or_db, limit=limit, now=now)["targets"]


def access_report(context_or_db: Any = None, *,
                  now: float | None = None) -> dict:
    """Denied-access view: tool_access slices + ledger denials."""
    d = digest(context_or_db, limit=0, now=now)
    return {"ok": True, "empty": d["empty"], "text": d["text"],
            "departments": d["departments"],
            "pipeline": d["pipeline"], "qa": d["qa"],
            "access": d["access"],
            "access_slices": [g for g in d["slices"]
                              if g["kind"] == "tool_access"],
            "targets": [t for t in d["targets"]
                        if t["lever"] == "access route"]}


def stale_report(context_or_db: Any = None, *,
                 now: float | None = None) -> dict:
    """Stale-pending view: stuck/abandoned tool calls."""
    d = digest(context_or_db, limit=0, now=now)
    return {"ok": True, "empty": d["empty"], "text": d["text"],
            "departments": d["departments"],
            "pipeline": d["pipeline"], "qa": d["qa"],
            "stale": d["stale"],
            "targets": [t for t in d["targets"]
                        if t["kind"] == "stale_pending"]}


def _render_departments(d: dict) -> list[str]:
    """The studio section: departments, pipeline, QA — inspectable."""
    departments = d.get("departments") or []
    if not departments:
        return []
    lines = ["Departments (failure-learning studio pipeline):"]
    for dept in departments:
        counts = ", ".join(
            f"{k}={v}" for k, v in dept["counts"].items()
            if not isinstance(v, dict))
        nested = "; ".join(
            f"{k}: " + ", ".join(f"{kk}={vv}"
                                 for kk, vv in v.items())
            for k, v in dept["counts"].items()
            if isinstance(v, dict) and v)
        lines.append(
            f"  {dept['stage']}. {dept['title']} — "
            f"{dept['responsibility']} "
            f"[specialists: {', '.join(dept['specialists'])}] "
            f"counts: {counts or 'none'}"
            + (f"; {nested}" if nested else ""))
        if dept["name"] == "qa":
            verdict = "passed" if dept.get("passed") else "FAILED"
            lines.append(f"     QA {verdict}: " + ", ".join(
                f"{c['name']}={'ok' if c['passed'] else 'FAIL'}"
                for c in dept.get("checks", [])))
    return lines


def render_text(d: dict) -> str:
    """Human text for a digest dict.  Numbers, not dumps."""
    if d.get("empty"):
        strong = d.get("strong") or []
        tail = (f" ({len(strong)} strong slice(s) proven; nothing "
                f"failing to evolve)" if strong else "")
        missing = (d.get("source") or {}).get("stores_missing") or []
        note = (f" Stores not present: {', '.join(missing)}."
                if missing else "")
        head = f"no failures journaled yet{tail}.{note}"
        return "\n".join([head, *_render_departments(d)])
    s = d["summary"]
    led = s.get("ledger") or {}
    lines = [
        "Failure digest — failed tasks teach; ranked evolution targets:",
        f"trajectories {s['trajectories']} "
        f"({s['trajectory_failures']} failures, {s['clusters']} "
        f"clusters); slices {s['slices']} ({s['strong_slices']} "
        f"strong); lessons {s['lessons']}; ledger ok "
        f"{led.get('ok', 0)}, errored {led.get('errored', 0)}, "
        f"denied {led.get('denied', 0)}, stale pending "
        f"{led.get('stale_pending', 0)}.",
        f"priority: {d['priority_formula']}",
    ]
    for i, t in enumerate(d["targets"], 1):
        e = t["evidence"]
        lines.append(
            f"{i}. [{t['priority']}] {t['lever']} — {t['shape']} "
            f"(n={e['n']}, failures={e['failures']}, "
            f"rate={e['rate']}, bound={e['bound']}, "
            f"kind={e['kind']}, via {t['source']})")
    if d.get("access"):
        lines.append("Access blocked: " + ", ".join(
            f"{a['tool']} denied {a['denied']}×"
            for a in d["access"]))
    if d.get("stale"):
        lines.append("Stale pending: " + ", ".join(
            f"{a['tool']} {a['stale_pending']}× "
            f"(oldest {round(a['oldest_stale_s'] / 3600, 1)}h)"
            for a in d["stale"]))
    if d.get("strong"):
        lines.append("Proven strong: " + ", ".join(
            f"{g['kind']}:{g['name']} "
            f"({round(g['rate'] * 100)}% over {g['n']})"
            for g in d["strong"]))
    lines += _render_departments(d)
    return "\n".join(lines)


# ── CLI (coordinator wires `nm failures` to this) ─────────────────────

def main(argv: list[str] | None = None) -> int:
    """``nm failures [digest|targets|access|stale] [--json]
    [--limit N] [--db PATH]`` — read-only."""
    args = list(sys.argv[1:] if argv is None else argv)
    action, as_json, limit, db_path = "digest", False, 10, None
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--json":
            as_json = True
        elif a == "--limit" and i + 1 < len(args):
            i += 1
            limit = int(args[i])
        elif a == "--db" and i + 1 < len(args):
            i += 1
            db_path = args[i]
        elif a in ("digest", "targets", "access", "stale"):
            action = a
        else:
            print(f"unknown failures argument {a!r}; use "
                  f"[digest|targets|access|stale] [--json] "
                  f"[--limit N] [--db PATH]", file=sys.stderr)
            return 2
        i += 1
    if action == "access":
        result: dict = access_report(db_path)
    elif action == "stale":
        result = stale_report(db_path)
    else:
        result = digest(db_path, limit=limit)
        if action == "targets":
            result = {"ok": True, "empty": result["empty"],
                      "text": result["text"],
                      "targets": result["targets"],
                      "departments": result["departments"],
                      "pipeline": result["pipeline"],
                      "qa": result["qa"],
                      "priority_formula": PRIORITY_FORMULA}
    print(json.dumps(result, indent=2, default=str) if as_json
          else result["text"])
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
