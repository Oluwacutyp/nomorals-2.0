"""bench department tool surface (wave 5).

Thin registration wrapper over :mod:`nomorals.bench`.
Actions: status | metrics | learning | doctor | history.
"""
from __future__ import annotations

from typing import Any

__all__ = ["register", "bench_query", "format_bench_query",
           "BENCH_QUERY_ACTIONS"]


def register(registry: Any) -> Any:
    @registry.register(
        "bench_department",
        description=("Bench department: status, metrics, learning "
                     "stats, doctor and run history. Parallel lanes, "
                     "honest baselines, learns success and failure."),
        capability="fs.read",
        parameters={"action": "str — status|metrics|learning|doctor|history|dept-speed"},
    )
    def _tool(action: str = "status") -> dict[str, Any]:
        from .. import bench as _b

        if action == "status":
            return {"ok": True, "status": _b.department_status()}
        if action == "metrics":
            return {"ok": True, "metrics": _b.metrics()}
        if action == "learning":
            return {"ok": True, "learning": _b.learning_stats()}
        if action == "doctor":
            return {"ok": True, "doctor": _b.doctor()}
        if action in ("dept-speed", "dept_speed", "speed-proof"):
            return {"ok": True, "speed_proofs": _b.department_speed_proofs()}
        if action == "history":
            return {"ok": True, "history": _b.run_history()}
        return {"ok": False, "error": f"unknown action {action!r}",
                "actions": ["status", "metrics", "learning", "doctor",
                            "history", "dept-speed"]}

    return _tool

# --- Wave 142: composed parity query ---
BENCH_QUERY_ACTIONS = (
    "status", "home", "sections", "metrics", "learning", "doctor",
    "history", "speed_proofs")
_BQ_ALIASES = {"dept-speed": "speed_proofs",
               "dept_speed": "speed_proofs",
               "speed-proof": "speed_proofs", "speed": "speed_proofs"}
_BQ_SOURCE = ("bench organ exactly (nomorals.bench department_status/"
              "metrics/learning_stats/doctor/run_history/"
              "department_speed_proofs); measured state, corrupt "
              "history lines counted, never faked")
_BQ_SECTIONS = (
    {"name": "status", "action": "status",
     "does": "registry, sizing, state paths and metrics"},
    {"name": "metrics", "action": "metrics",
     "does": "runs recorded, honest runs, baseline, learning"},
    {"name": "learning", "action": "learning",
     "does": "bench outcomes in the department-learning ledger"},
    {"name": "doctor", "action": "doctor",
     "does": "honest health checks, paged"},
    {"name": "history", "action": "history",
     "does": "recorded runs newest first, paged"},
    {"name": "speed_proofs", "action": "speed_proofs",
     "does": "measured dept speed/starvation proofs (POST)"},
)


def _bq_err(msg, kind="bad_input", action=""):
    return {"ok": False, "action": action, "error": msg,
            "error_kind": kind, "source": _BQ_SOURCE}


def _bq_page(rows, limit, offset, total=None):
    page = rows[offset:offset + limit] if total is None else rows
    tot = len(rows) if total is None else total
    return page, {"count": len(page), "total": tot,
                  "has_more": offset + len(page) < tot}


def bench_query(action="status", *, limit=20, offset=0, organ=None):
    """Composed surface over the bench organ exactly; validation
    before any history/learning/proof touch, no second bench layer.
    Speed proofs run real measured work and record learning, so the
    endpoint keeps them POST-only; reads never invent a run."""
    action = str(action or "status").strip().lower()
    action = _BQ_ALIASES.get(action, action)
    if action not in BENCH_QUERY_ACTIONS:
        return _bq_err(
            f"unknown bench action {action!r} — one of "
            f"{', '.join(BENCH_QUERY_ACTIONS)}", action=action)
    for n, v in (("limit", limit), ("offset", offset)):
        if isinstance(v, bool) or not isinstance(v, int):
            return _bq_err(f"{n} must be an integer", action=action)
    if limit < 1 or offset < 0:
        return _bq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if organ is not None and not callable(organ):
        return _bq_err("organ must be callable", action=action)

    def _default(name, **kw):
        from .. import bench as _b
        return getattr(_b, name)(**kw)

    run = organ or _default
    base = {"ok": True, "action": action,
            "actions": list(BENCH_QUERY_ACTIONS),
            "source": _BQ_SOURCE,
            "write": action == "speed_proofs"}
    try:
        if action in ("home", "sections"):
            page, meta = _bq_page([dict(s) for s in _BQ_SECTIONS],
                                  limit, offset)
            return {**base, "sections": page, **meta,
                    "note": "history/metrics read recorded runs; "
                            "speed_proofs measures live and records"}
        if action == "history":
            out = run("run_history", limit=offset + limit)
            runs = list(out.get("runs") or [])[offset:offset + limit]
            page, meta = _bq_page(runs, limit, offset,
                                  total=int(out.get("total") or 0))
            return {**base, "runs": page,
                    "corrupt_lines": out.get("corrupt_lines", 0),
                    "path": out.get("path"), **meta}
        if action == "doctor":
            out = run("doctor")
            checks = list(out.get("checks") or [])
            page, meta = _bq_page(checks, limit, offset)
            return {**base, "doctor_ok": bool(out.get("ok")),
                    "checks": page, **meta}
        if action == "speed_proofs":
            out = run("department_speed_proofs")
            proofs = out.get("proofs") or {}
            rows = [{"department": k, **(v if isinstance(v, dict)
                                         else {"result": v})}
                    for k, v in proofs.items()]
            page, meta = _bq_page(rows, limit, offset)
            return {**base, "proofs_ok": bool(out.get("ok")),
                    "proofs": page, **meta}
        key = {"status": ("department_status", "status"),
               "metrics": ("metrics", "metrics"),
               "learning": ("learning_stats", "learning")}[action]
        return {**base, key[1]: run(key[0])}
    except Exception as exc:  # noqa: BLE001 - honest upstream
        return _bq_err(f"{type(exc).__name__}: {exc}",
                       kind="upstream", action=action)


def format_bench_query(out):
    if not out.get("ok"):
        return f"Bench: {out.get('error', 'failed')}"
    a = out.get("action")
    if a in ("home", "sections"):
        return "\n".join(f"{s['name']} — {s['does']}"
                         for s in out["sections"])
    if a == "history":
        if not out["runs"]:
            return "No bench runs recorded yet."
        return "\n".join(
            f"run honest={r.get('honest')} "
            f"errors={r.get('errors') or []}" for r in out["runs"])
    if a == "doctor":
        head = "Bench doctor ok." if out["doctor_ok"] \
            else "Bench doctor found problems."
        return "\n".join([head] + [
            f"{'ok' if c.get('ok') else 'FAIL'} {c.get('check')}: "
            f"{c.get('detail', '')}".rstrip()
            for c in out["checks"]])
    if a == "speed_proofs":
        if not out["proofs"]:
            return "No speed proofs returned."
        return "\n".join(
            f"{p.get('department')}: "
            f"{'ok' if p.get('ok') else 'failed'}"
            for p in out["proofs"])
    if a == "metrics":
        m = out.get("metrics") or {}
        return (f"{m.get('runs_recorded', 0)} runs recorded, "
                f"{m.get('honest_runs', 0)} honest, baseline "
                f"{'present' if m.get('baseline_present') else 'absent'}.")
    if a == "learning":
        lrn = out.get("learning") or {}
        if lrn.get("error"):
            return f"Bench learning unknown: {lrn['error']}"
        return f"Bench learning known={lrn.get('known')}."
    st = out.get("status") or {}
    m = st.get("metrics") or {}
    return (f"Bench {st.get('department', '')}: "
            f"{m.get('runs_recorded', 0)} runs recorded.").strip()
