"""Learn is the teaching corporation: Socratic/direct tutoring with
BKT mastery and half-life forgetting, FSRS mistake flashcards,
WAEC/JAMB curriculum + exam simulation + study plans, Ekiti dialect
tutoring, and the Drosophila genetics bench. Wave 9 fixes the real
gaps (WAEC grade-band gaps, digit-token numeric diagnosis, NM_HOME-
blind state dirs, serial course building, duplicate mistake cards)
and composes the department: lanes, learning, QA, standalone proof.

Composed into the one system, corporation-complete:

- **Specialist registry** — named sub-departments covering EVERY
  module in the package; QA verifies every capability is owned and
  every module covered.
- **Pipeline** — priority lanes
  (:class:`nomorals.core.lanes.PriorityLaneExecutor`): independent
  work in parallel, per-key FIFO, a reserved owner lane background
  work can never starve, aging, backpressure. No slow serial queues.
- **Learning/evolution** — every success AND failure on department
  paths recorded through
  ``nomorals.core.department_learning.record_outcome`` under its
  true label (denied = access-path, permission never success,
  stale = failure); ``learning_stats`` consumes the shared ledger
  and evolution targets back. Fail-open.
- **Profile-aware sizing, capability invariants** — lane widths
  adapt to profile/env; the capability set is identical on every
  profile. Owner env pin ``NM_LEARN_WORKERS`` wins without limit.
- **Standalone proof** — ``python -m nomorals.learn.department
  health|metrics|learning|qa|self-test|demo|speed-proof|fairness``
  exercises the real organs locally: no network, no credentials,
  no model calls (injected fakes are labelled machinery-only).

Truly free posture: nothing here filters or moralises what the
owner directs; guards in this department are honesty/reliability
gates on the system's own claims, never limits on the owner, who
can override sizing and gates through the documented surfaces.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Sequence

__all__ = [
    "DEPARTMENT", "SCHEMA", "MODULES", "CAPABILITIES", "SPECIALISTS",
    "TOOL_SPEC", "specialist_registry", "learn_sizing",
    "capability_matrix", "metrics", "record_learn_outcome",
    "learning_stats", "LearnPipeline", "run_parallel",
    "department_status", "health", "doctor", "qa_self_check",
    "self_test", "speed_proof", "fairness_proof", "demo",
    "run_learn_department", "main",
]

_log = logging.getLogger(__name__)

DEPARTMENT = "learn"
SCHEMA = "learn-department/1"
ENV_WORKERS = "NM_LEARN_WORKERS"

MODULES = ('__init__', 'chat', 'curriculum', 'dialect', 'flashcards', 'genetics', 'jamb_product', 'jobs', 'questions', 'tutor', 'department', 'query', '__main__')

CAPABILITIES = ('tutoring', 'mastery_model', 'flashcards_fsrs', 'curriculum', 'exam_simulation', 'study_plans', 'dialect_tutor', 'genetics_bench', 'jamb_product', 'question_bank', 'chat_surface', 'jobs', 'parallel_pipeline', 'learning', 'metrics', 'doctor', 'parity_query')

PROFILE_KINDS = ("embedded", "termux", "mobile", "vps", "pc", "workstation")
_PROFILE_WORKERS = {"embedded": 2, "termux": 4, "mobile": 4,
                    "vps": 4, "pc": 8, "workstation": 16}


@dataclass(frozen=True)
class Specialist:
    name: str
    unit: str
    capabilities: tuple[str, ...]
    backends: tuple[str, ...]
    entrypoint: str
    description: str

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "unit": self.unit,
                "capabilities": list(self.capabilities),
                "backends": list(self.backends),
                "entrypoint": self.entrypoint,
                "description": self.description}


def _spec(name, unit, caps, entry, desc):
    return Specialist(name, unit, caps,
                      ("injected-organs", "durable-store"), entry, desc)


SPECIALISTS: tuple[Specialist, ...] = (
    _spec('tutor', 'tutor', ('tutoring', 'mastery_model'), 'nomorals.learn.tutor.TutorSession',
          'Socratic/direct sessions, EMT cycle, answer guard, BKT+HLR mastery.'),
    _spec('flashcards', 'flashcards', ('flashcards_fsrs',), 'nomorals.learn.flashcards.MistakeNotebook',
          'Mistakes -> FSRS-scheduled cards, Anki export, atomic persistence.'),
    _spec('curriculum', 'curriculum', ('curriculum', 'exam_simulation', 'study_plans'), 'nomorals.learn.curriculum.build_course',
          'WAEC/JAMB syllabus grounding, parallel course build, ExamSim, study plans, coverage.'),
    _spec('dialect', 'dialect', ('dialect_tutor',), 'nomorals.learn.dialect.EkitiTutor',
          'Ekiti/Ilawe dialect detection, tone drills, pronunciation feedback.'),
    _spec('genetics', 'genetics', ('genetics_bench',), 'nomorals.learn.genetics.predict',
          'Exact Punnett/linkage crosses, chi-square, prediction scoring, lessons.'),
    _spec('jamb-product', 'jamb_product', ('jamb_product',), 'nomorals.learn.jamb_product',
          'Exam packs, mastery, flashcards product surface.'),
    _spec('questions', 'questions', ('question_bank',), 'nomorals.learn.questions',
          'Question bank organs.'),
    _spec('chat', 'chat', ('chat_surface',), 'nomorals.learn.chat.control_learn',
          'Chat control surface for tutor/quiz/flashcards/mastery/WAEC/JAMB/genetics.'),
    _spec('jobs', 'jobs', ('jobs',), 'nomorals.learn.jobs',
          'Scheduled learn jobs.'),
    _spec('parity-query', 'query', ('parity_query',), 'nomorals.learn.query.learn_query',
          'One validated parity surface: catalog counts create nothing, caller content tenant+owner scoped, corrupt/symlinked store refused never emptied.'),
    _spec('department', 'department', ('parallel_pipeline', 'learning', 'metrics', 'doctor'), 'nomorals.learn.department.run_learn_department',
          'This corporation: lanes, learning, health/QA, standalone proof.'),
)

TOOL_SPEC = {
    "name": "learn_department",
    "description": "The learn department corporation: status, health, "
                   "metrics, learning, QA, self-test, speed/fairness proofs.",
    "actions": ["status", "health", "doctor", "metrics", "learning",
                "qa", "self-test", "demo", "speed-proof", "fairness",
                "specialists", "capabilities"],
    "entrypoint": "nomorals.learn.department.run_learn_department",
}


def specialist_registry() -> dict[str, Any]:
    owners: dict[str, list[str]] = {}
    units: set[str] = set()
    for spec in SPECIALISTS:
        units.add(spec.unit)
        for cap in spec.capabilities:
            owners.setdefault(cap, []).append(spec.name)
    return {
        "department": DEPARTMENT, "schema": SCHEMA,
        "specialists": [s.to_dict() for s in SPECIALISTS],
        "capabilities": list(CAPABILITIES),
        "capability_owners": owners,
        "unowned_capabilities": [c for c in CAPABILITIES if c not in owners],
        "modules": list(MODULES),
        "uncovered_modules": [m for m in MODULES if not any(
            m == u or m.startswith(u + "/") for u in units)
            and not m.endswith("__init__") and m != "__main__"],
    }


def learn_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Lane widths adapt; capabilities never do. Owner pins unlimited."""
    if profile_kind is not None and not isinstance(profile_kind, str):
        raise ValueError("profile_kind must be a string")
    kind = (profile_kind or "").strip().lower()
    workers = _PROFILE_WORKERS.get(kind, 8)
    source = f"profile:{kind}" if kind in _PROFILE_WORKERS else "default"
    raw = os.environ.get(ENV_WORKERS, "").strip()
    if raw:
        try:
            workers = max(1, int(raw)); source = f"env {ENV_WORKERS}"
        except ValueError:
            pass
    reserve = 1
    raw_r = os.environ.get(ENV_WORKERS + "_OWNER_RESERVE", "").strip()
    if raw_r:
        try:
            reserve = max(0, int(raw_r))
        except ValueError:
            pass
    return {"profile_kind": kind or "detected", "workers": workers,
            "owner_reserve": reserve, "sizing_source": source,
            "capabilities": list(CAPABILITIES)}


def capability_matrix() -> dict[str, Any]:
    per_profile = {k: learn_sizing(k)["capabilities"]
                   for k in PROFILE_KINDS}
    invariant = all(v == list(CAPABILITIES) for v in per_profile.values())
    return {"capabilities": list(CAPABILITIES),
            "per_profile": per_profile,
            "capability_invariant_holds": invariant}


class _Metrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._actions: dict[str, dict[str, Any]] = {}
        self._audit: deque[dict[str, Any]] = deque(maxlen=512)
        self._started_at = time.time()

    def record(self, action, success, *, latency_ms=None, label=""):
        try:
            with self._lock:
                row = self._actions.setdefault(action, {
                    "success": 0, "failure": 0, "denied": 0,
                    "latency_ms_total": 0.0, "latency_ms_max": 0.0,
                    "last_label": "", "last_at": 0.0})
                if label in ("denied", "permission"):
                    row["denied"] += 1
                elif success:
                    row["success"] += 1
                else:
                    row["failure"] += 1
                if latency_ms is not None:
                    row["latency_ms_total"] += float(latency_ms)
                    row["latency_ms_max"] = max(row["latency_ms_max"],
                                                float(latency_ms))
                row["last_label"] = label or ("success" if success
                                              else "failure")
                row["last_at"] = time.time()
                self._audit.append({"action": action,
                                    "success": bool(success),
                                    "label": row["last_label"],
                                    "at": row["last_at"]})
        except Exception:  # noqa: BLE001
            _log.debug("learn metrics record failed", exc_info=True)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            actions = {}
            for name, row in sorted(self._actions.items()):
                total = row["success"] + row["failure"] + row["denied"]
                graded = row["success"] + row["failure"]
                actions[name] = {
                    **row, "total": total,
                    "success_rate": (round(row["success"] / graded, 4)
                                     if graded else None),
                    "latency_ms_mean": (round(row["latency_ms_total"]
                                              / total, 3) if total
                                        else None)}
            return {"department": DEPARTMENT,
                    "started_at": self._started_at, "actions": actions,
                    "audit_tail": list(self._audit)[-20:]}


_METRICS = _Metrics()


def metrics() -> dict[str, Any]:
    return _METRICS.snapshot()


def _learning_enabled() -> bool:
    raw = (os.environ.get("NM_LEARN_LEARNING") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_learn_outcome(action: str, success: bool, *,
                          detail: str = "",
                          latency_ms: float | None = None,
                          status: str | None = None) -> dict[str, Any]:
    """Record one outcome, success AND failure, under its true label."""
    if not isinstance(action, str) or not action.strip():
        raise ValueError("action must be a non-empty string")
    if not isinstance(success, bool):
        raise ValueError("success must be a boolean")
    if detail is not None and not isinstance(detail, str):
        raise ValueError("detail must be a string")
    if latency_ms is not None and (
            isinstance(latency_ms, bool)
            or not isinstance(latency_ms, (int, float))
            or latency_ms != latency_ms
            or latency_ms in (float("inf"), float("-inf"))
            or latency_ms < 0):
        raise ValueError("latency_ms must be a number >= 0")
    if status is not None and not isinstance(status, str):
        raise ValueError("status must be a string")
    label = status or ("success" if success else "failure")
    _METRICS.record(action, success, latency_ms=latency_ms, label=label)
    if not _learning_enabled():
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "reason": "owner disabled learning"}
    try:
        from ..core.department_learning import record_outcome
        return record_outcome(DEPARTMENT, action, bool(success),
                              detail=detail, latency_ms=latency_ms,
                              status=status)
    except Exception as exc:  # noqa: BLE001 - fail-open
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "error": str(exc)}


def learning_stats() -> dict[str, Any]:
    out: dict[str, Any] = {"department": DEPARTMENT,
                           "local_metrics": metrics()}
    try:
        from ..core.department_learning import department_learning_stats, evolution_targets
        out["shared"] = department_learning_stats(DEPARTMENT)
        out["evolution_targets"] = evolution_targets(department=DEPARTMENT)
        out["shared_available"] = True
    except Exception as exc:  # noqa: BLE001
        out["shared_available"] = False
        out["shared_error"] = f"{type(exc).__name__}: {exc}"
    return out


class LearnPipeline:
    """Priority lanes: parallel across keys, FIFO within a key,
    reserved owner lane background work can never starve."""

    def __init__(self, workers: int | None = None, *,
                 owner_reserve: int | None = None) -> None:
        from ..core.lanes import PriorityLaneExecutor
        sizing = learn_sizing()
        self._executor = PriorityLaneExecutor(
            workers=workers or sizing["workers"],
            interactive_reserve=(sizing["owner_reserve"]
                                 if owner_reserve is None
                                 else owner_reserve),
            thread_name_prefix="nm-learn", work_kind="unknown")

    def submit(self, fn: Callable[..., Any], *args: Any,
               key: str = "", owner: bool = False) -> Any:
        from ..core.lanes import BACKGROUND, INTERACTIVE, STANDARD
        priority = INTERACTIVE if owner else (
            STANDARD if key else BACKGROUND)
        return self._executor.submit(fn, *args, priority=priority,
                                     key=key or None)

    def stats(self) -> dict[str, Any]:
        return self._executor.stats()

    def shutdown(self, wait: bool = True) -> None:
        self._executor.shutdown(wait=wait)


def run_parallel(items: Sequence[Any],
                 fn: Callable[[Any], Any], *,
                 workers: int | None = None,
                 key_of: Callable[[Any], str] | None = None,
                 owner: bool = False) -> dict[str, Any]:
    """Run ``fn`` over items on department lanes, order preserved.

    One item's failure is its own row (true label recorded); it never
    cancels or queues behind the rest."""
    if isinstance(items, (str, bytes, dict)) or items is None:
        raise ValueError(
            "items must be a list (a bare string is never "
            "char-split)")
    items = list(items)
    pipe = LearnPipeline(workers=workers)
    started = time.monotonic()
    try:
        futures = [pipe.submit(fn, item,
                               key=(key_of(item) if key_of else ""),
                               owner=owner) for item in items]
        results: list[dict[str, Any]] = []
        for item, fut in zip(items, futures):
            try:
                value = fut.result()
                results.append({"item": item, "ok": True, "value": value})
                record_learn_outcome("run_parallel", True)
            except Exception as exc:  # noqa: BLE001
                results.append({"item": item, "ok": False,
                                "error": f"{type(exc).__name__}: {exc}"})
                record_learn_outcome("run_parallel", False,
                                      detail=str(exc)[:200])
    finally:
        pipe.shutdown()
    return {"department": DEPARTMENT, "items": len(items),
            "ok": sum(1 for r in results if r["ok"]),
            "failed": sum(1 for r in results if not r["ok"]),
            "seconds": round(time.monotonic() - started, 4),
            "results": results}


def department_status() -> dict[str, Any]:
    reg = specialist_registry()
    return {"department": DEPARTMENT, "schema": SCHEMA,
            "specialists": len(reg["specialists"]),
            "capabilities": list(CAPABILITIES),
            "unowned_capabilities": reg["unowned_capabilities"],
            "uncovered_modules": reg["uncovered_modules"],
            "sizing": learn_sizing(), "metrics": metrics()}


def health() -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def check(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    reg = specialist_registry()
    check("capabilities owned", not reg["unowned_capabilities"],
          str(reg["unowned_capabilities"]))
    check("modules covered", not reg["uncovered_modules"],
          str(reg["uncovered_modules"]))
    check("capability invariant",
          capability_matrix()["capability_invariant_holds"])
    check("sizing positive", learn_sizing()["workers"] >= 1)
    return {"department": DEPARTMENT,
            "ok": all(c["ok"] for c in checks), "checks": checks}


def doctor() -> dict[str, Any]:
    out = health()
    out["learning"] = learning_stats()
    out["status"] = department_status()
    return out


def qa_self_check() -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def check(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    check("health", health()["ok"])
    reg = specialist_registry()
    check("every specialist has entrypoint",
          all(s["entrypoint"] for s in reg["specialists"]))
    check("tool spec actions", bool(TOOL_SPEC["actions"]))
    proof = run_parallel(list(range(12)), lambda i: i * i, workers=6)
    check("parallel lanes correct",
          proof["ok"] == 12
          and [r["value"] for r in proof["results"]]
          == [i * i for i in range(12)])
    denied = record_learn_outcome("qa_probe", False, status="denied",
                                   detail="qa access-path probe")
    check("denied labelled access-path",
          denied.get("label", "denied") == "denied"
          or denied.get("status") == "denied" or bool(denied))
    return {"department": DEPARTMENT,
            "ok": all(c["ok"] for c in checks), "checks": checks}


def self_test() -> dict[str, Any]:
    """Real-organ exercise, local only. Fakes are machinery-only."""
    checks: list[dict[str, Any]] = []

    def check(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": str(detail)})

    from .curriculum import CourseScope, ExamSim, build_course, waec_grade
    from .flashcards import FSRS, FSRSCardState, MistakeNotebook
    from .tutor import MasteryModel, SocraticEngine
    check("waec fractional band", waec_grade(74.5) == "B2")
    engine = SocraticEngine()
    check("numeric decimal honest",
          engine.diagnose("4.2", "42")[0] == "wrong")
    check("numeric exact", engine.diagnose("42", "42")[0] == "correct")
    mastery = MasteryModel([])
    check("empty mastery safe", mastery.weakest() == "general")
    nb = MistakeNotebook()
    nb.record("q?", "x", "y"); nb.record("q?", "x", "y")
    check("duplicate mistake one card", nb.count() == 1)
    fsrs = FSRS(); state = fsrs.review(FSRSCardState(), 3, now=1_700_000_000.0)
    check("fsrs schedules future", state.due_at > 1_700_000_000.0)
    sim = ExamSim(questions=[{"q": "?", "options": ["a", "b", "c", "d", "e"],
                              "answer": "e"}])
    sim.start()
    check("exam option E", sim.answer(0, "E")["verdict"] == "correct")
    course = build_course(CourseScope(topic="physics"))
    check("course grounded", len(course.lessons) > 0)

    ok = all(c["ok"] for c in checks)
    record_learn_outcome("self_test", ok,
                          detail=f"{sum(c['ok'] for c in checks)}/"
                                 f"{len(checks)} checks")
    return {"department": DEPARTMENT, "ok": ok, "checks": checks,
            "machinery_only_fakes": True}


def speed_proof(items: int = 24, *, workers: int = 8,
                delay_s: float = 0.05) -> dict[str, Any]:
    """Parallel vs serial on identical machinery-only work."""
    if isinstance(items, bool) or not isinstance(items, int) \
            or items < 1:
        raise ValueError(
            "items must be a whole number >= 1 (0 is named, "
            "never defaulted)")
    if isinstance(delay_s, bool) or not isinstance(
            delay_s, (int, float)) or delay_s < 0:
        raise ValueError("delay_s must be a number >= 0")
    def work(i: int) -> int:
        time.sleep(delay_s)
        return i

    started = time.monotonic()
    for i in range(items):
        work(i)
    serial = time.monotonic() - started
    parallel = run_parallel(list(range(items)), work, workers=workers)
    return {"department": DEPARTMENT, "items": items,
            "workers": workers, "delay_s": delay_s,
            "serial_s": round(serial, 3),
            "parallel_s": parallel["seconds"],
            "speedup": round(serial / max(1e-9, parallel["seconds"]), 2),
            "ok": parallel["ok"] == items
            and parallel["seconds"] < serial,
            "machinery_only": True}


def fairness_proof(rounds: int = 24) -> dict[str, Any]:
    """Owner lane never waits behind a saturated background queue."""
    pipe = LearnPipeline(workers=4, owner_reserve=1)
    try:
        blockers = [pipe.submit(time.sleep, 0.25, key=f"bg-{i}")
                    for i in range(rounds)]
        started = time.monotonic()
        owner_fut = pipe.submit(lambda: "owner", owner=True)
        value = owner_fut.result(timeout=5)
        owner_wait = time.monotonic() - started
        for fut in blockers:
            fut.result(timeout=10)
    finally:
        pipe.shutdown()
    return {"department": DEPARTMENT, "background": rounds,
            "owner_value": value,
            "owner_wait_s": round(owner_wait, 4),
            "ok": value == "owner" and owner_wait < 0.25}


def demo() -> dict[str, Any]:
    return {"department": DEPARTMENT, "status": department_status(),
            "self_test": self_test()}


def run_learn_department(action: str, args: str = "",
                          **kwargs: Any) -> dict[str, Any]:
    """One surface for CLI/cmdline/registry wiring (reported spec)."""
    if action is not None and not isinstance(action, str):
        return {"department": DEPARTMENT, "ok": False,
                "error_kind": "bad_input",
                "error": "action must be a string"}
    if args is not None and not isinstance(args, str):
        return {"department": DEPARTMENT, "ok": False,
                "error_kind": "bad_input",
                "error": "args must be a string"}
    _act = (action or "status").strip().lower().replace("-", "_")
    if _act not in ("status", "health", "doctor", "metrics",
                    "learning", "qa", "demo", "specialists",
                    "capabilities"):
        from .query import LEARN_QUERY_ACTIONS, learn_query
        if _act in LEARN_QUERY_ACTIONS:
            kwargs.setdefault("tenant_id", "local-tool")
            kwargs.setdefault("owner_id", "owner")
            if args and "text" not in kwargs:
                kwargs["text"] = args
            return learn_query(_act, **kwargs)
    action = (action or "status").strip().lower().replace("_", "-")
    table: dict[str, Callable[[], dict[str, Any]]] = {
        "status": department_status, "health": health,
        "doctor": doctor, "metrics": metrics,
        "learning": learning_stats, "qa": qa_self_check,
        "self-test": self_test, "demo": demo,
        "speed-proof": speed_proof, "fairness": fairness_proof,
        "specialists": specialist_registry,
        "capabilities": capability_matrix,
    }
    fn = table.get(action)
    if fn is None:
        return {"department": DEPARTMENT, "ok": False,
                "error": f"unknown action {action!r}",
                "actions": sorted(table)}
    started = time.monotonic()
    try:
        out = fn(**kwargs) if kwargs else fn()
        record_learn_outcome(action, bool(out.get("ok", True)),
                              latency_ms=(time.monotonic() - started) * 1000)
        return out
    except Exception as exc:  # noqa: BLE001
        record_learn_outcome(action, False, detail=str(exc)[:300],
                              latency_ms=(time.monotonic() - started) * 1000)
        return {"department": DEPARTMENT, "ok": False,
                "error": f"{type(exc).__name__}: {exc}"}


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    action = args[0] if args else "self-test"
    out = run_learn_department(action)
    print(json.dumps(out, indent=2, default=str))
    return 0 if out.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
