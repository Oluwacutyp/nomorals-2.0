"""Living-learning organ: journal -> grade -> lesson -> policy.

Devon learns from what it does (owner ASI rung, 2026-12-12).  The
pieces existed as separate organs — ``cog_trajectories`` fed by LLM
serving, calibration replay, failure KB proposals — but Devon's own
ACTIONS (slash commands, missions, tool calls) were never graded as
one general population, no lesson was extracted from them, and no
learned weight ever reached brain dispatch.  This module is that
general mechanism, not a one-off:

1. **Journal.**  :func:`record_action` is the one call any organ
   makes when an action finishes — command, mission, tool, job.
   Rows land in ``cog_trajectories`` under ``task_kind='action:<kind>'``
   so calibration/failure machinery reads them with everything else.
   Fail-open, async, never blocks the caller.
2. **Grade.**  :func:`grade_slices` scores every (kind, name) slice
   recency-weighted with a Wilson lower bound — small samples grade
   as unknown, never as failure.  Tool-call outcomes are graded from
   the existing ``tool_calls`` audit ledger too, so tools learn even
   where no organ journaled them.
3. **Lesson.**  :func:`extract_lessons` turns graded slices and
   failure clusters into persisted lesson records (``cog_lessons``):
   verdict (strong / weak / failing), the evidence (n, rate, bound),
   and guidance generated FROM the numbers.  Lessons are journaled
   data the brain digests — never a raw dump served to the owner.
4. **Policy.**  :func:`policy_weight` is the dynamic adjustment brain
   dispatch consumes: a slice with enough evidence and a poor bound
   earns a brain pass (standalone promotes to needs-brain); a strong
   slice keeps its derived mode.  No hardcoded routing — the weight
   is the journal's own track record, recomputed live, bounded, and
   inert below the evidence floor.

The hourly pass (:func:`run_learning_pass`, durable job like the
calibration loop) extracts lessons so the digest the brain reads is
always current.  Nothing here auto-edits code; policy movement is
bounded and reversible by the next outcomes.
"""

from __future__ import annotations

import json
import math
import os
import time
from typing import Any

from ..core.ids import new_short_id
from ..core.logging_setup import get_logger
from .trajectories import TrajectoryStore, wilson_lower

__all__ = [
    "LEARNING_JOB",
    "MIN_EVIDENCE",
    "record_action",
    "grade_slices",
    "extract_lessons",
    "lessons",
    "policy_weight",
    "policy_promotes_brain",
    "record_promotion",
    "promotion_stats",
    "promote_if_weak",
    "digest_for_brain",
    "run_learning_pass",
    "ensure_learning_job",
]

_log = get_logger(__name__)

# TrajectoryStore construction runs DDL + a migration probe; doing it
# on every record_action put schema work on the dispatch hot path.
# Cache one store per Database identity (bounded; identity-checked so
# a recycled id can never alias a different database).
_STORE_CACHE: dict[int, tuple[Any, Any]] = {}
_STORE_CACHE_MAX = 8


def _store_for(db: Any) -> Any:
    key = id(db)
    hit = _STORE_CACHE.get(key)
    if hit is not None and hit[0] is db:
        return hit[1]
    store = TrajectoryStore(db)
    if len(_STORE_CACHE) >= _STORE_CACHE_MAX:
        _STORE_CACHE.clear()
    _STORE_CACHE[key] = (db, store)
    return store

LEARNING_JOB = "living learning tick"

#: Outcomes needed before a slice's grade may move policy.  Below
#: this the slice is unknown — the prior rules, nothing promotes.
MIN_EVIDENCE = 8
#: Wilson lower bound under which a slice is failing its owner.
WEAK_BOUND = 0.55
#: Bound at/above which a slice is proven strong.
STRONG_BOUND = 0.80
_HALF_LIFE_DAYS = 14.0

_LESSONS_DDL = """
CREATE TABLE IF NOT EXISTS cog_lessons (
    id          TEXT PRIMARY KEY,
    kind        TEXT NOT NULL,
    name        TEXT NOT NULL,
    verdict     TEXT NOT NULL,
    n           INTEGER NOT NULL DEFAULT 0,
    rate        REAL NOT NULL DEFAULT 0.0,
    bound       REAL NOT NULL DEFAULT 0.0,
    guidance    TEXT NOT NULL DEFAULT '',
    evidence    TEXT NOT NULL DEFAULT '{}',
    created_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cog_lessons_kind_name
    ON cog_lessons(kind, name, created_at);
"""


def _db_of(context_or_db: Any) -> Any:
    """Accept a Database, a path, or a context carrying ``.db``.

    A context with no ``.db`` resolves to None — never to the
    context itself: ``TrajectoryStore`` stringifies whatever it is
    handed into a database path, so passing the context through
    minted junk directories named after the context's repr (seen
    from a GeneralAgent test whose fake context had ``db=None``).
    """
    if context_or_db is None:
        return None
    db = getattr(context_or_db, "db", None)
    if db is not None:
        return db
    if isinstance(context_or_db, (str, os.PathLike)):
        return context_or_db
    if hasattr(context_or_db, "query"):
        return context_or_db  # a Database (or a duck-typed one)
    return None


def record_action(context_or_db: Any, *, kind: str, name: str,
                  success: bool, latency_s: float = 0.0,
                  surface: str = "", detail: str = "",
                  status: str = "", sync: bool = False) -> bool:
    """Journal one finished Devon action.  Fail-open, never raises.

    ``kind`` is the action family (command / mission / tool / job /
    any organ's own word); ``name`` the specific action.  This is
    the general seam — new organs learn by calling this once.

    True labels: ``status="denied"``/``"permission"`` record an
    access-path slice (``<kind>_access``), never a competence
    success/failure — permission alone is never success;
    ``status="stale"``/``"errored"`` are failures whatever the
    ``success`` flag says.  Plain calls keep the old shape.
    """
    db = _db_of(context_or_db)
    if db is None or not kind or not name:
        return False
    label = str(status or "").strip().lower()
    if label in ("denied", "permission"):
        kind = f"{kind}_access"
        success = label == "permission"
        detail = detail or label
    elif label in ("stale", "errored", "failure"):
        success = False
        detail = detail or label
    try:
        _store_for(db).record(
            task_kind=f"action:{kind}",
            capability=surface or kind,
            tool=name,
            success=bool(success),
            latency_s=float(latency_s or 0.0),
            error="" if success else (detail or "action failed")[:500],
            sync=sync,
        )
        return True
    except Exception as exc:  # noqa: BLE001 - journaling never breaks work
        _log.debug("living_learning record_action failed: %s", exc)
        return False


def _rows(db: Any, sql: str, params: tuple = ()) -> list:
    try:
        return [tuple(r.values()) if isinstance(r, dict) else tuple(r)
                for r in db.query(sql, params)]
    except Exception:  # noqa: BLE001 - grading degrades to empty
        return []


def _grade(n: int, weighted_rate: float) -> dict:
    bound = wilson_lower(weighted_rate * n, n) if n else 0.0
    if n < MIN_EVIDENCE:
        verdict = "unknown"
    elif bound >= STRONG_BOUND:
        verdict = "strong"
    elif bound < WEAK_BOUND:
        verdict = "failing" if weighted_rate < 0.5 else "weak"
    else:
        verdict = "weak"
    return {"n": n, "rate": round(weighted_rate, 4),
            "bound": round(float(bound), 4), "verdict": verdict}


def grade_slices(context_or_db: Any, *, kind: str | None = None,
                 name: str | None = None,
                 now: float | None = None) -> list[dict]:
    """Grade every journaled action slice, worst bound first.

    Recency-weighted (14-day half-life, same ruler as trajectories).
    Tool slices also fold in the ``tool_calls`` audit ledger when it
    exists. Every outcome teaches, under its true label:

    - ``status='ok'`` with no error: success.
    - ``status='error'`` (or a recorded error): failure. Failed
      tasks are the richest lessons — they grade the slice down,
      promote a brain pass, and feed failure clusters.
    - Denied: the tool never ran, so it says nothing about the
      tool's competence — but it is still learned, as a separate
      ``tool_access`` slice grading the access path, so the brain
      learns which routes get blocked and need another way in.
    - Pending: no outcome yet, ungraded while fresh. Pending for
      over an hour is a stuck/abandoned task, and grades as
      failure — silence is an outcome too.

    Permission alone is never counted as success.
    """
    db = _db_of(context_or_db)
    if db is None:
        return []
    now = time.time() if now is None else now
    # Filter in SQL, not after loading every action row ever written:
    # policy_weight() on the dispatch hot path asks for ONE slice and
    # used to full-scan the journal + ledger to answer.
    sql = ("SELECT task_kind, tool, success, created_at "
           "FROM cog_trajectories WHERE task_kind LIKE 'action:%'")
    params: tuple = ()
    if kind:
        sql += " AND task_kind = ?"
        params += (f"action:{kind}",)
    if name is not None:
        sql += " AND tool = ?"
        params += (name,)
    rows = _rows(db, sql, params)
    agg: dict[tuple[str, str], list[float]] = {}
    for task_kind, tool, success, created in rows:
        k = str(task_kind)[len("action:"):]
        if kind and k != kind:
            continue
        age_days = max(0.0, (now - float(created or now)) / 86400.0)
        w = math.pow(0.5, age_days / _HALF_LIFE_DAYS)
        slot = agg.setdefault((k, str(tool)), [0.0, 0.0, 0])
        slot[0] += w * (1.0 if success else 0.0)
        slot[1] += w
        slot[2] += 1
    if kind in (None, "tool", "tool_access"):
        ledger_sql = ("SELECT tool, decision, status, error, created_at "
                      "FROM tool_calls")
        ledger_params: tuple = ()
        if name is not None:
            ledger_sql += " WHERE tool = ?"
            ledger_params = (name,)
        ledger = _rows(db, ledger_sql, ledger_params)
        if not ledger:
            # Older ledgers without outcome columns carry ONLY the
            # permission decision.  Permission alone is never success:
            # an allowed call grades the access path (below), a denied
            # one grades it down — neither invents a task outcome.
            legacy_sql = ("SELECT tool, decision, created_at "
                          "FROM tool_calls")
            if name is not None:
                legacy_sql += " WHERE tool = ?"
            ledger = [(tool, decision, "", "", created)
                      for tool, decision, created in _rows(
                          db, legacy_sql, ledger_params)]
        for tool, decision, status, error, created in ledger:
            status = str(status or "").strip().lower()
            decision = str(decision or "").strip().lower()
            age_s = max(0.0, now - float(created or now))
            if decision == "deny" or status == "denied":
                # Learned, but as an access-path slice: the route
                # was blocked, the tool itself was never tested.
                slice_kind, outcome = "tool_access", 0.0
            elif status == "ok" and not str(error or "").strip():
                slice_kind, outcome = "tool", 1.0
            elif status == "error" or str(error or "").strip():
                slice_kind, outcome = "tool", 0.0
            elif status == "pending" and age_s > 3600.0:
                # Stuck/abandoned: a task that never finishes is a
                # failure the system must learn from, not ignore.
                slice_kind, outcome = "tool", 0.0
            else:
                # Fresh pending / unknown: no task outcome yet.
                slice_kind, outcome = None, 0.0
            w = math.pow(0.5, (age_s / 86400.0) / _HALF_LIFE_DAYS)
            if slice_kind and kind in (None, slice_kind):
                slot = agg.setdefault((slice_kind, str(tool)),
                                      [0.0, 0.0, 0])
                slot[0] += w * outcome
                slot[1] += w
                slot[2] += 1
            if decision == "allow" and kind in (None, "tool_access"):
                # The access path worked; grade it alongside the
                # denials so its rate means something.
                slot = agg.setdefault(("tool_access", str(tool)),
                                      [0.0, 0.0, 0])
                slot[0] += w
                slot[1] += w
                slot[2] += 1
    out = []
    for (k, name), (wins, total_w, n) in agg.items():
        rate = wins / total_w if total_w else 0.5
        out.append({"kind": k, "name": name, **_grade(n, rate)})
    out.sort(key=lambda g: (g["bound"], -g["n"]))
    return out


def _guidance(g: dict) -> str:
    pct = round(g["rate"] * 100)
    if g["kind"] == "tool_access" and g["verdict"] in ("weak",
                                                      "failing"):
        return (f"access to {g['name']} is {g['verdict']} "
                f"({pct}% allowed over {g['n']} attempts) — the "
                f"route keeps getting blocked; learn another way "
                f"in (grant, confirmation, or alternate tool) "
                f"instead of retrying the same door.")
    if g["verdict"] == "strong":
        return (f"{g['kind']} {g['name']} is proven ({pct}% over "
                f"{g['n']} outcomes) — trust its deterministic path.")
    if g["verdict"] in ("weak", "failing"):
        return (f"{g['kind']} {g['name']} is {g['verdict']} ({pct}% "
                f"over {g['n']} outcomes) — brain pass promoted; "
                f"digest its output, watch for its failure shape.")
    return (f"{g['kind']} {g['name']} has only {g['n']} outcomes — "
            f"unknown, no policy movement yet.")


def extract_lessons(context_or_db: Any, *,
                    now: float | None = None) -> list[dict]:
    """Persist one lesson per graded slice with enough evidence."""
    db = _db_of(context_or_db)
    if db is None:
        return []
    now = time.time() if now is None else now
    graded = [g for g in grade_slices(db, now=now)
              if g["n"] >= MIN_EVIDENCE]
    made: list[dict] = []
    try:
        db.executescript(_LESSONS_DDL)
        # Idempotent pass: the hourly tick used to append a fresh
        # duplicate lesson per slice every run, growing cog_lessons
        # forever and tying lessons() latest-per-slice.  Skip slices
        # whose latest lesson already carries this exact verdict.
        latest = {(r[0], r[1]): (r[2], r[3], r[4], r[5]) for r in _rows(
            db, "SELECT kind, name, verdict, n, rate, bound"
                " FROM cog_lessons WHERE id IN ("
                "  SELECT id FROM cog_lessons c WHERE c.created_at = ("
                "   SELECT MAX(created_at) FROM cog_lessons"
                "   WHERE kind = c.kind AND name = c.name))")}
        graded = [g for g in graded
                  if latest.get((g["kind"], g["name"]))
                  != (g["verdict"], g["n"], g["rate"], g["bound"])]
        for g in graded:
            lesson = {**g, "guidance": _guidance(g),
                      "created_at": now}
            db.execute(
                "INSERT INTO cog_lessons (id, kind, name, verdict,"
                " n, rate, bound, guidance, evidence, created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (new_short_id(), g["kind"], g["name"], g["verdict"],
                 g["n"], g["rate"], g["bound"], lesson["guidance"],
                 json.dumps(g), now))
            made.append(lesson)
    except Exception as exc:  # noqa: BLE001 - pass degrades, never dies
        _log.debug("living_learning extract failed: %s", exc)
        return made
    return made


def lessons(context_or_db: Any, *, limit: int = 20) -> list[dict]:
    """Latest lesson per slice, worst first."""
    db = _db_of(context_or_db)
    if db is None:
        return []
    rows = _rows(
        db,
        "SELECT kind, name, verdict, n, rate, bound, guidance,"
        " created_at FROM cog_lessons WHERE id IN ("
        " SELECT id FROM cog_lessons c WHERE c.created_at = ("
        "  SELECT MAX(created_at) FROM cog_lessons"
        "  WHERE kind = c.kind AND name = c.name))"
        " ORDER BY bound ASC LIMIT ?", (int(limit),))
    out: list[dict] = []
    seen: set[tuple] = set()
    for r in rows:  # tie-duplicates from pre-idempotence passes
        if (r[0], r[1]) in seen:
            continue
        seen.add((r[0], r[1]))
        out.append({"kind": r[0], "name": r[1], "verdict": r[2],
                    "n": r[3], "rate": r[4], "bound": r[5],
                    "guidance": r[6], "created_at": r[7]})
    return out


def policy_weight(context_or_db: Any, *, kind: str, name: str) -> float:
    """Learned trust weight in [0.5, 1.5]; 1.0 = no evidence, inert.

    Derived live from the journal slice — never a stored table that
    can rot.  Strong slices weigh up, failing slices weigh down.
    """
    for g in grade_slices(context_or_db, kind=kind, name=name):
        if g["name"] == name:
            if g["n"] < MIN_EVIDENCE:
                return 1.0
            return round(max(0.5, min(1.5, 0.5 + g["bound"])), 4)
    return 1.0


def policy_promotes_brain(context_or_db: Any, *, kind: str,
                          name: str) -> tuple[bool, str]:
    """Should dispatch promote this slice to a brain pass?

    True only with real evidence of weakness — the journal's verdict,
    not a hardcoded list.  Returns (promote, reason-for-the-record).
    """
    for g in grade_slices(context_or_db, kind=kind, name=name):
        if g["name"] == name:
            if g["n"] >= MIN_EVIDENCE and g["bound"] < WEAK_BOUND:
                return True, (
                    f"living-learning: {kind} {name} graded "
                    f"{g['verdict']} ({round(g['rate'] * 100)}% over "
                    f"{g['n']} outcomes, bound {g['bound']}) — "
                    f"brain pass promoted")
            return False, ""
    return False, ""


def record_promotion(context_or_db: Any, *, kind: str, name: str,
                     source: str = "dispatch") -> bool:
    """Telemetry for one promotion firing. Fail-open, never raises.

    A durable counter (``living_learning.promotions.total``) plus the
    last promotion, in the kv store — the loop is observable without
    grepping logs. The log line carries the same fact.

    Ported from feat/agi-groundwork by the learn-all substrate
    round (same source as :func:`promote_if_weak` below).
    """
    db = _db_of(context_or_db)
    if db is None or not kind or not name:
        return False
    try:
        from ..storage.kv import KVStore
        kv = KVStore(db)
        kv.incr("living_learning.promotions.total")
        kv.set("living_learning.promotions.last", {
            "kind": kind, "name": name, "source": source,
            "at": time.time()})
    except Exception as exc:  # noqa: BLE001 - telemetry never breaks work
        _log.debug("living_learning record_promotion failed: %s", exc)
        return False
    _log.info("living-learning promotion: %s %s via %s",
              kind, name, source)
    return True


def promotion_stats(context_or_db: Any) -> dict[str, Any]:
    """Promotion telemetry so far: total fired + the last one."""
    db = _db_of(context_or_db)
    if db is None:
        return {"total": 0, "last": None}
    try:
        from ..storage.kv import KVStore
        kv = KVStore(db)
        total = int(kv.get_int("living_learning.promotions.total", 0))
        last = kv.get("living_learning.promotions.last")
        return {"total": total,
                "last": last if isinstance(last, dict) else None}
    except Exception:  # noqa: BLE001 - telemetry degrades to zero
        return {"total": 0, "last": None}


def promote_if_weak(context_or_db: Any, *, kind: str, name: str,
                    source: str = "dispatch") -> tuple[bool, str]:
    """Promotion check that also records the firing.

    The one call both dispatch gates (command + scheduled-job tool)
    use: :func:`policy_promotes_brain` stays the pure query for
    tests; this is the firing path, and every firing is counted.
    """
    promote, why = policy_promotes_brain(context_or_db, kind=kind,
                                         name=name)
    if promote:
        record_promotion(context_or_db, kind=kind, name=name,
                         source=source)
    return promote, why


def digest_for_brain(context_or_db: Any, *, limit: int = 8) -> str:
    """Compact lesson digest for brain context.  Numbers, not dumps:
    the brain reads this and digests it into its own judgment."""
    rows = lessons(context_or_db, limit=limit)
    if not rows:
        rows = [g for g in grade_slices(context_or_db)
                if g["n"] >= MIN_EVIDENCE][:limit]
        rows = [{**g, "guidance": _guidance(g)} for g in rows]
    lines = []
    if rows:
        lines = ["Living-learning lessons (graded from my own outcomes):"]
        lines += [f"- {r['guidance']}" for r in rows]
    # One-line promotion count, not a dump: the loop is observable
    # in the same digest that carries its lessons.
    stats = promotion_stats(context_or_db)
    if stats["total"] > 0:
        last = stats["last"] or {}
        tail = ""
        if last.get("kind") and last.get("name"):
            tail = f" (last: {last['kind']} {last['name']} via " \
                   f"{last.get('source', '?')})"
        lines.append(f"Living-learning promotions fired: "
                     f"{stats['total']}{tail}.")
    lines += _strategies_digest(context_or_db, limit=4)
    return "\n".join(lines)


def _strategies_digest(context_or_db: Any, *, limit: int = 4) -> list[str]:
    """Learned strategies (transferable tactics) for the digest.

    The ``cog_strategies`` table is the living-learning spine's
    transfer rung: a tactic proven in one domain, proposable in
    another.  The universal learner feeds it via
    :func:`nomorals.cognition.strategies.promote_lesson`; the brain
    reads the best few here, live, every turn.  Fail-open — a
    missing table or a dead store contributes nothing.
    """
    try:
        from .strategies import strategies as _strategies

        rows = _strategies(context_or_db, limit=limit)
    except Exception:  # noqa: BLE001 - digest degrades, never dies
        return []
    if not rows:
        return []
    out = ["Learned strategies (tactics proven before, proposable "
           "in new tasks):"]
    for r in rows:
        out.append(f"- {r['name']}: {r['tactic']} "
                   f"({round(r['rate'] * 100)}% over {r['n']}, "
                   f"bound {r['bound']})")
    return out


def run_learning_pass(context_or_db: Any) -> dict:
    """One hourly pass: grade, extract lessons, report the shape."""
    made = extract_lessons(context_or_db)
    graded = grade_slices(context_or_db)
    return {
        "slices": len(graded),
        "lessons": len(made),
        "promotions": promotion_stats(context_or_db),
        "failing": [f"{g['kind']}:{g['name']}" for g in graded
                    if g["verdict"] == "failing"],
        "weak": [f"{g['kind']}:{g['name']}" for g in graded
                 if g["verdict"] == "weak"],
        "strong": [f"{g['kind']}:{g['name']}" for g in graded
                   if g["verdict"] == "strong"],
    }


LEARNING_TOOL = "__living_learning__"
LEARNING_SPEC = "every 1h"


def ensure_learning_job(scheduler: Any, *,
                        spec: str = LEARNING_SPEC) -> Any:
    """Durable hourly lesson-extraction job (calibration-loop shape)."""
    if scheduler is None:
        return None
    try:
        from ..scheduler.ensure import ensure_job
        return ensure_job(scheduler, LEARNING_JOB, spec, "tool",
                          {"tool": LEARNING_TOOL, "args": {}},
                          routine=True)
    except Exception as exc:  # noqa: BLE001 - wiring degrades honestly
        _log.debug("living_learning ensure job failed: %s", exc)
        return None
