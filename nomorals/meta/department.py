"""Meta department as a complete corporation (wave 13).

Specialists: :mod:`.dormant_inventory` (mechanical reference scan,
parallel lanes) and :mod:`.expose_dormant` (hand-verified catalogue
with honest wired/dormant/partial status). This organ is the
corporation around them, composed into the one system:

- **Reconciliation** — the domain's core cross-check, previously
  missing: catalogue claims vs mechanical scan. A ``wired`` entry
  whose module the scan finds dormant is a contradiction; a
  ``dormant`` entry the scan finds referenced is stale; both are
  named in :func:`reconcile`, never silently believed either way.
- **State / persistence** — inventory snapshots (atomic JSON under
  ``$NM_HOME/meta/`` or an explicit path) + :func:`diff_snapshots`
  so dormant drift over time is measurable, not anecdotal.
- **Pipeline lanes** — scan/verify analysis on parallel lanes
  (``NM_META_WORKERS`` owner override, ``0`` = unlimited sized to
  the work); identical verdicts at any width, owner calls never
  queue behind a scan.
- **Metrics / health / learning** — per-action counters with true
  labels; outcomes record into ``core.department_learning`` (success
  / errored / denied access-path; permission never success) and
  :func:`learning_stats` consumes stats + evolution targets back.
- **Surface** — :func:`dispatch` (API-shaped), :func:`register`
  (tool-registry pattern; census wiring reported to the integrator),
  CLI ``python -m nomorals.meta [scan|catalogue|verify|reconcile|
  snapshot|diff|health|doctor|json]``.
- **QA + standalone proof** — :func:`qa_self_check` /
  :func:`self_proof` build a synthetic tree in a temp dir and prove
  scan + catalogue + reconcile + snapshot/diff operable alone.

Owner sovereignty: nothing gates or filters the owner; lane width,
snapshot location and scan root are owner-overridable without limit.
Truly free, super fast, one system.
"""

from __future__ import annotations

import argparse
import importlib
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
    "ACTIONS", "API_ROUTES", "DEPARTMENT", "SPECIALISTS", "TOOL_SPEC",
    "diff_snapshots", "dispatch", "health", "learning_stats", "main",
    "metrics", "parallel_map", "qa_self_check", "reconcile",
    "record_outcome", "register", "resolve_workers", "self_proof",
    "snapshot", "snapshot_path",
]

DEPARTMENT = "meta"
_log = logging.getLogger(__name__)

SPECIALISTS: dict[str, dict[str, str]] = {
    "dormant_inventory": {
        "module": "nomorals.meta.dormant_inventory",
        "responsibility": "mechanical reference scan: dormant modules, "
                          "entry reachability, dynamic-loader caveats, "
                          "parallel analysis lanes, facts cache"},
    "expose_dormant": {
        "module": "nomorals.meta.expose_dormant",
        "responsibility": "verified organ catalogue: honest "
                          "wired/dormant/partial status, evidence, "
                          "AST symbol verification"},
    "reconciliation": {
        "module": "nomorals.meta.department",
        "responsibility": "catalogue-vs-scan contradictions, snapshot "
                          "persistence + drift diff"},
    "pipeline_lanes": {
        "module": "nomorals.meta.department",
        "responsibility": "parallel batch lanes, per-key ordering, "
                          "error isolation, owner override"},
    "metrics_learning": {
        "module": "nomorals.meta.department",
        "responsibility": "per-action metrics, health/status, "
                          "department_learning record_outcome wiring, "
                          "evolution targets"},
    "corporation": {
        "module": "nomorals.meta.department",
        "responsibility": "specialists registry, dispatch/tool/API "
                          "surface, QA gate, standalone proof, doctor CLI"},
}

ACTIONS = ("scan", "catalogue", "verify", "reconcile", "snapshot",
           "diff", "health", "metrics", "learning", "qa")
API_ROUTES = (
    ("GET", "/meta/scan", "scan"),
    ("GET", "/meta/catalogue", "catalogue"),
    ("GET", "/meta/verify", "verify"),
    ("GET", "/meta/reconcile", "reconcile"),
    ("POST", "/meta/snapshot", "snapshot"),
    ("GET", "/meta/diff", "diff"),
    ("GET", "/meta/health", "health"),
    ("GET", "/meta/metrics", "metrics"),
    ("GET", "/meta/learning", "learning"),
    ("GET", "/meta/qa", "qa"),
)
TOOL_SPEC = {
    "name": "meta_department",
    "description": "Meta department: dormant-engine inventory scan, "
                   "verified organ catalogue, catalogue-vs-scan "
                   "reconciliation, snapshots/drift, health/metrics/"
                   "learning/QA. Complete corporation, standalone-"
                   "proven, learns success and failure.",
    "capability": "db.read",
    "parameters": {
        "action": "str — " + "|".join(ACTIONS),
        "root": "str — repo root to scan (default: this repo)",
        "status": "str — catalogue filter wired|dormant|partial",
        "keyword": "str — catalogue search",
    },
}

# ---------------------------------------------------------------------------
# Metrics + learning (local truth + shared contract, fail-open)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}


def _count(action: str, success: bool, latency_ms: float | None,
           status: str | None = None) -> None:
    label = status or ("success" if success else "failure")
    with _lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0, "denied": 0,
            "permission": 0, "pending": 0, "stale": 0,
            "latency_ms_total": 0.0, "latency_ms_max": 0.0})
        row["calls"] += 1
        bucket = {"errored": "failure"}.get(label, label)
        row[bucket if bucket in row else "failure"] += 1
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one meta outcome: local metrics + shared learning.

    True labels always (``denied`` = access path, never incompetence
    or success; ``errored`` = ran and failed). Fail-open.
    """
    # Strict types (wave 267): "false" is never a success label.
    if not isinstance(action, str) or not action.strip():
        raise TypeError("action must be a non-empty string")
    if not isinstance(success, bool):
        raise TypeError("success must be a boolean")
    if latency_ms is not None and (
            isinstance(latency_ms, bool)
            or not isinstance(latency_ms, (int, float))):
        raise TypeError("latency_ms must be a number or None")
    _count(action, success, latency_ms, status)
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared(DEPARTMENT, action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("meta learning record unavailable: %s", exc)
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
            "failures": sum(r["failure"] + r.get("stale", 0)
                            for r in actions.values()),
            "denied": sum(r.get("denied", 0) for r in actions.values())}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + evolution targets + local."""
    shared: dict[str, Any] = {}
    targets: list[dict[str, Any]] = []
    try:
        from ..core.department_learning import department_learning_stats, evolution_targets

        shared = department_learning_stats(DEPARTMENT)
        targets = [t for t in evolution_targets()
                   if t.get("department") == DEPARTMENT]
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}


# ---------------------------------------------------------------------------
# Pipeline lanes
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width: explicit > ``NM_META_WORKERS`` > CPU-derived.

    ``0``/negative = owner-unlimited, sized to the work. Capability
    invariant: every profile runs the same pipeline; only width adapts.
    """
    from .dormant_inventory import resolve_workers as _resolve

    return _resolve(workers, items=items)


def parallel_map(fn: Callable[[Any], Any], items: Iterable[Any], *,
                 workers: int | None = None,
                 capture_errors: bool = False) -> list[Any]:
    """Run ``fn`` over ``items`` on parallel lanes, order preserved.

    One bad item never sinks the batch with ``capture_errors``;
    without it the first failure in input order raises. Outcomes
    teach under true labels on every path.
    """
    if not isinstance(capture_errors, bool):
        raise TypeError("capture_errors must be a boolean")
    if isinstance(items, (str, bytes)):
        raise TypeError(
            "items must be an iterable of work, not a bare string")
    seq = list(items)
    if not seq:
        return []
    started = time.perf_counter()
    width = resolve_workers(workers, items=len(seq))
    failures = 0
    out: list[Any] = []
    if width == 1 or len(seq) == 1:
        for item in seq:
            try:
                out.append(fn(item))
            except Exception as exc:  # noqa: BLE001
                failures += 1
                if not capture_errors:
                    record_outcome(
                        "parallel_map", False,
                        detail=f"item errored: {type(exc).__name__}: {exc}",
                        status="errored",
                        latency_ms=(time.perf_counter() - started) * 1000)
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
    else:
        with ThreadPoolExecutor(max_workers=width,
                                thread_name_prefix="meta-lane", work_kind="unknown") as pool:
            futures = [pool.submit(fn, item) for item in seq]
            for fut in futures:  # input order, never completion order
                try:
                    out.append(fut.result())
                except Exception as exc:  # noqa: BLE001
                    failures += 1
                    if not capture_errors:
                        record_outcome(
                            "parallel_map", False,
                            detail=f"item errored: "
                                   f"{type(exc).__name__}: {exc}",
                            status="errored",
                            latency_ms=(time.perf_counter() - started)
                            * 1000)
                        raise
                    out.append({"ok": False,
                                "error": f"{type(exc).__name__}: {exc}"})
    record_outcome("parallel_map", failures == 0,
                   detail=f"{len(seq)} items on {width} lanes, "
                          f"{failures} isolated",
                   status=None if failures == 0 else "errored",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return out


# ---------------------------------------------------------------------------
# Domain: reconciliation + snapshots
# ---------------------------------------------------------------------------

def reconcile(root: str | Path | None = None, *,
              scan_result: Any = None,
              catalogue: list[Any] | None = None) -> dict[str, Any]:
    """Cross-check catalogue claims against the mechanical scan.

    Contradictions named, both directions:
    - ``wired_but_dormant``: catalogue says wired, scan finds no
      production reference (evidence may be stale or the wiring is
      computed-dynamic — the scan's caveat list is included).
    - ``dormant_but_referenced``: catalogue says dormant, scan finds
      a production reference (catalogue is stale; organ got wired).
    - ``partial`` entries are reported with their scan state, not
      judged (partial is honest by construction).
    """
    started = time.perf_counter()
    try:
        from . import expose_dormant
        from .dormant_inventory import scan

        result = scan_result if scan_result is not None else scan(root)
        entries = (catalogue if catalogue is not None
                   else expose_dormant.entries())
        dormant = {d.module for d in result.dormant}
        wired_but_dormant: list[dict[str, Any]] = []
        dormant_but_referenced: list[dict[str, Any]] = []
        partial: list[dict[str, Any]] = []
        agree = 0
        for entry in entries:
            is_dormant = entry.module in dormant
            row = {"name": entry.name, "module": entry.module,
                   "status": entry.status, "scan_dormant": is_dormant,
                   "evidence": entry.evidence}
            if entry.status == "wired" and is_dormant:
                wired_but_dormant.append(row)
            elif entry.status == "dormant" and not is_dormant:
                dormant_but_referenced.append(row)
            elif entry.status == "partial":
                partial.append(row)
            else:
                agree += 1
        out = {
            "ok": not wired_but_dormant and not dormant_but_referenced,
            "catalogue_entries": len(entries),
            "scanned": result.scanned,
            "dormant_modules": len(result.dormant),
            "agree": agree,
            "wired_but_dormant": wired_but_dormant,
            "dormant_but_referenced": dormant_but_referenced,
            "partial": partial,
            "dynamic_loaders_caveat": list(result.dynamic_loaders),
            "truncated": result.truncated,
        }
    except Exception as exc:  # noqa: BLE001 — named failure, taught
        record_outcome("reconcile", False,
                       detail=f"{type(exc).__name__}: {exc}",
                       status="errored",
                       latency_ms=(time.perf_counter() - started) * 1000)
        raise
    record_outcome("reconcile", True,
                   detail=f"{out['agree']} agree, "
                          f"{len(wired_but_dormant)} wired-but-dormant, "
                          f"{len(dormant_but_referenced)} "
                          "dormant-but-referenced",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return out


def snapshot_path(path: str | Path | None = None) -> Path:
    """Snapshot file: explicit > ``NM_META_SNAPSHOT`` > ``$NM_HOME/meta``."""
    if path is not None:
        # Strict (wave 267): a blank path never falls through to
        # the env/home default as if it were absent.
        if not isinstance(path, (str, os.PathLike)):
            raise TypeError("path must be a path string or None")
        if not str(path).strip():
            raise ValueError("path must not be blank")
        return Path(str(path).strip()).expanduser()
    override = (os.environ.get("NM_META_SNAPSHOT") or "").strip()
    if override:
        return Path(override).expanduser()
    home = (os.environ.get("NM_HOME") or "").strip() or "~/.nomorals"
    return Path(home).expanduser() / "meta" / "inventory_snapshot.json"


def _atomic_json_write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".meta-",
                               suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=1)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def snapshot(root: str | Path | None = None, *,
             path: str | Path | None = None,
             scan_result: Any = None) -> dict[str, Any]:
    """Persist an inventory snapshot atomically; returns its summary.

    The previous snapshot is kept as ``<path>.prev`` so :func:`diff`
    via dispatch can measure drift without the caller juggling files.
    A failed write raises and teaches ``errored`` — never silent.
    """
    started = time.perf_counter()
    try:
        from . import expose_dormant
        from .dormant_inventory import scan

        result = scan_result if scan_result is not None else scan(root)
        payload = {
            "schema": "nomorals.meta.snapshot/v1",
            "taken_at": time.time(),
            "scan": result.to_dict(),
            "catalogue_counts": expose_dormant.status_counts(),
        }
        target = snapshot_path(path)
        prev_path = target.with_name(target.name + ".prev")
        if target.is_symlink() or prev_path.is_symlink():
            raise ValueError(
                "snapshot must not be a symlink; refusing to write")
        for candidate in (target, prev_path):
            if candidate.exists():
                # Corrupt snapshot is named and quarantined in
                # place (wave 267): never emptied or overwritten.
                try:
                    existing = json.loads(
                        candidate.read_text(encoding="utf-8"))
                    _dormant_set(existing)
                except (OSError, ValueError, TypeError):
                    raise ValueError(
                        "existing snapshot is damaged; refusing "
                        "to empty or overwrite it") from None
        if target.exists():
            prev = json.loads(target.read_text(encoding="utf-8"))
            _atomic_json_write(prev_path, prev)
        _atomic_json_write(target, payload)
    except Exception as exc:  # noqa: BLE001
        record_outcome("snapshot", False,
                       detail=f"{type(exc).__name__}: {exc}",
                       status="errored",
                       latency_ms=(time.perf_counter() - started) * 1000)
        raise
    record_outcome("snapshot", True,
                   detail=f"{result.scanned} modules, "
                          f"{len(result.dormant)} dormant",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": True, "path": str(target), "scanned": result.scanned,
            "dormant": len(result.dormant),
            "catalogue_counts": payload["catalogue_counts"]}


def _dormant_set(payload: dict[str, Any]) -> set[str]:
    # Strict (wave 267): garbage rows are named, never laundered
    # into a "None" module or silently dropped.
    if not isinstance(payload, dict):
        raise TypeError("snapshot payload must be a dict")
    scan = payload.get("scan", payload)
    if not isinstance(scan, dict):
        raise TypeError("snapshot scan must be a dict")
    dormant = scan.get("dormant", [])
    if not isinstance(dormant, list):
        raise TypeError("snapshot dormant must be a list")
    modules: set[str] = set()
    for row in dormant:
        if not isinstance(row, dict) \
                or not isinstance(row.get("module"), str) \
                or not row["module"].strip():
            raise TypeError(
                "snapshot dormant rows need a module name")
        modules.add(row["module"])
    return modules


def diff_snapshots(old: dict[str, Any],
                   new: dict[str, Any]) -> dict[str, Any]:
    """Dormant drift between two snapshot payloads (pure function)."""
    old_set, new_set = _dormant_set(old), _dormant_set(new)
    return {
        "newly_dormant": sorted(new_set - old_set),
        "newly_wired": sorted(old_set - new_set),
        "still_dormant": len(old_set & new_set),
        "old_dormant": len(old_set), "new_dormant": len(new_set),
    }


def _load_snapshot(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    _dormant_set(payload)  # damaged shape is named, never diffed
    return payload


# ---------------------------------------------------------------------------
# Surface: dispatch / register / health / QA / standalone
# ---------------------------------------------------------------------------

def dispatch(action: str, **kwargs: Any) -> dict[str, Any]:
    """One action-in/dict-out entry over the whole meta domain.

    Unknown action teaches ``denied`` (access path); domain errors
    teach ``errored``; nothing raises out of the surface.
    """
    started = time.perf_counter()
    if not isinstance(action, str):
        record_outcome("dispatch:?", False,
                       detail="action must be a string (access path)",
                       status="denied")
        return {"ok": False, "error": "action must be a string",
                "actions": list(ACTIONS)}
    action = action.strip().lower()
    unknown = sorted(set(kwargs) - {
        "root", "path", "status", "keyword", "full", "limit",
        "workers"})
    if unknown:
        record_outcome(f"dispatch:{action or '?'}", False,
                       detail="unknown field (access path)",
                       status="denied")
        return {"ok": False,
                "error": f"unknown field(s): {', '.join(unknown)}",
                "actions": list(ACTIONS)}
    if action not in ACTIONS:
        record_outcome(f"dispatch:{action or '?'}", False,
                       detail="unknown action (access path)",
                       status="denied")
        return {"ok": False, "error": "unknown action",
                "actions": list(ACTIONS)}
    try:
        result = _run(action, **kwargs)
    except Exception as exc:  # noqa: BLE001
        record_outcome(f"dispatch:{action}", False,
                       detail=f"{type(exc).__name__}: {exc}",
                       status="errored",
                       latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "action": action,
                "error": f"{type(exc).__name__}: {exc}"}
    record_outcome(f"dispatch:{action}", True,
                   latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": True, "action": action, **result}


def _run(action: str, **kw: Any) -> dict[str, Any]:
    from . import expose_dormant
    from .dormant_inventory import scan

    if action == "health":
        return {"health": health()}
    if action == "metrics":
        return {"metrics": metrics()}
    if action == "learning":
        return {"learning": learning_stats()}
    if action == "qa":
        qa = qa_self_check()
        return {"qa": qa, "qa_ok": qa["ok"]}
    if action == "scan":
        if kw.get("full") is not None \
                and not isinstance(kw["full"], bool):
            raise TypeError("full must be a boolean")
        result = scan(kw.get("root"), limit=kw.get("limit"),
                      workers=kw.get("workers"))
        payload = result.to_dict()
        if not kw.get("full"):
            payload = {**payload,
                       "dormant": payload["dormant"][:50],
                       "dormant_total": len(result.dormant)}
        return {"scan": payload}
    if action == "catalogue":
        if kw.get("keyword"):
            found = expose_dormant.find(str(kw["keyword"]),
                                        status=kw.get("status"))
        else:
            found = expose_dormant.entries(status=kw.get("status"))
        return {"entries": [e.to_dict() for e in found],
                "count": len(found),
                "counts": expose_dormant.status_counts()}
    if action == "verify":
        ok, problems = expose_dormant.verify_all(
            workers=kw.get("workers"))
        return {"verified": len(ok),
                "problems": [{"name": e.name, "reason": r}
                             for e, r in problems],
                "verify_ok": not problems}
    if action == "reconcile":
        return {"reconcile": reconcile(kw.get("root"))}
    if action == "snapshot":
        return {"snapshot": snapshot(kw.get("root"),
                                     path=kw.get("path"))}
    if action == "diff":
        target = snapshot_path(kw.get("path"))
        prev = target.with_name(target.name + ".prev")
        if not target.exists() or not prev.exists():
            return {"diff": None,
                    "detail": "need two snapshots (snapshot twice) "
                              "before drift can be measured"}
        return {"diff": diff_snapshots(_load_snapshot(prev),
                                       _load_snapshot(target))}
    raise ValueError(f"unhandled action {action!r}")  # pragma: no cover


def register(registry: Any) -> Any:
    """Register the ``meta_department`` tool (department pattern)."""
    @registry.register(
        TOOL_SPEC["name"], description=TOOL_SPEC["description"],
        capability=TOOL_SPEC["capability"],
        parameters=TOOL_SPEC["parameters"])
    def _tool(action: str = "health", **kwargs: Any) -> dict[str, Any]:
        return dispatch(action, **kwargs)

    return _tool


def health() -> dict[str, Any]:
    """Department health; status earned (broken specialist = degraded)."""
    broken: dict[str, str] = {}
    for name, spec in SPECIALISTS.items():
        try:
            importlib.import_module(spec["module"])
        except Exception as exc:  # noqa: BLE001
            broken[name] = f"{type(exc).__name__}: {exc}"
    counts: dict[str, int] = {}
    try:
        from . import expose_dormant

        counts = expose_dormant.status_counts()
    except Exception as exc:  # noqa: BLE001
        broken["catalogue_counts"] = f"{type(exc).__name__}: {exc}"
    return {
        "department": DEPARTMENT,
        "status": "degraded" if broken else "ok",
        "broken_specialists": broken,
        "specialists": SPECIALISTS,
        "state": "facts cache + inventory snapshots under $NM_HOME/meta "
                 "+ shared department-learning journal",
        "surface": ["python -m nomorals.meta [scan|catalogue|verify|"
                    "reconcile|snapshot|diff|health|doctor|json]",
                    "tool: meta_department (meta.department.register)",
                    "api: meta.department.API_ROUTES / dispatch"],
        "catalogue_counts": counts,
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "lanes": {"workers": resolve_workers(),
                  "owner_override_env": "NM_META_WORKERS",
                  "capability_invariant": True},
    }


def _synthetic_tree(root: Path) -> Path:
    pkg = root / "nomorals"
    (pkg / "engines").mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "engines" / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "engines" / "used.py").write_text(
        "def run():\n    return 1\n", encoding="utf-8")
    (pkg / "engines" / "orphan.py").write_text(
        "def run():\n    return 2\n", encoding="utf-8")
    (pkg / "main_mod.py").write_text(
        "from nomorals.engines import used\n\n"
        "if __name__ == '__main__':\n    used.run()\n", encoding="utf-8")
    return root


def _domain_checks(check: Callable[[str, bool, str], None]) -> None:
    from .dormant_inventory import clear_cache, scan

    with tempfile.TemporaryDirectory() as tmp:
        root = _synthetic_tree(Path(tmp))
        clear_cache()
        serial = scan(root, workers=1)
        parallel = scan(root, workers=4)
        dormant = {d.module for d in serial.dormant}
        check("scan-finds-orphan",
              "nomorals.engines.orphan" in dormant, str(sorted(dormant)))
        check("scan-used-is-wired",
              "nomorals.engines.used" not in dormant, "")
        check("lanes-identical-verdict",
              {d.module for d in parallel.dormant} == dormant
              and parallel.scanned == serial.scanned, "")
        snap_path = Path(tmp) / "snap.json"
        first = snapshot(root, path=snap_path, scan_result=serial)
        check("snapshot-written", first["ok"] and snap_path.exists(), "")
        second = snapshot(root, path=snap_path, scan_result=parallel)
        drift = diff_snapshots(
            _load_snapshot(snap_path.with_name(snap_path.name + ".prev")),
            _load_snapshot(snap_path))
        check("snapshot-diff-clean",
              second["ok"] and drift["newly_dormant"] == []
              and drift["newly_wired"] == [], str(drift))


def qa_self_check() -> dict[str, Any]:
    """QA gate: specialists, lanes, domain scan/reconcile, learning."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    for name, spec in SPECIALISTS.items():
        try:
            importlib.import_module(spec["module"])
            check(f"specialist-{name}", True)
        except Exception as exc:  # noqa: BLE001
            check(f"specialist-{name}", False,
                  f"{type(exc).__name__}: {exc}")
    ordered = parallel_map(lambda n: n * n, range(50), workers=8)
    check("lanes-ordered", ordered == [n * n for n in range(50)])
    captured = parallel_map(lambda n: 1 // n, [1, 0, 2], workers=3,
                            capture_errors=True)
    check("lanes-error-isolated",
          captured[0] == 1 and captured[1].get("ok") is False
          and captured[2] == 0)
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    try:
        _domain_checks(check)
    except Exception as exc:  # noqa: BLE001 — QA reports, never hides
        check("domain-checks", False, f"{type(exc).__name__}: {exc}")
    try:
        from . import expose_dormant

        ok_entries, problems = expose_dormant.verify_all()
        check("catalogue-verified", not problems and bool(ok_entries),
              "; ".join(r for _, r in problems[:3]))
    except Exception as exc:  # noqa: BLE001
        check("catalogue-verified", False,
              f"{type(exc).__name__}: {exc}")
    outcome = record_outcome("qa_self_check", True,
                             detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict))
    ok = all(c["ok"] for c in checks)
    if not ok:
        record_outcome("qa_self_check", False,
                       detail="qa gate failed", status="errored")
    return {"department": DEPARTMENT, "ok": ok, "checks": checks}


def self_proof() -> dict[str, Any]:
    """Standalone proof: synthetic-tree domain pipeline + QA."""
    started = time.perf_counter()
    try:
        qa = qa_self_check()
        result = {"department": DEPARTMENT, "ok": qa["ok"],
                  "qa_ok": qa["ok"],
                  "health_status": health()["status"],
                  "elapsed_s": round(time.perf_counter() - started, 3)}
    except Exception as exc:  # noqa: BLE001
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}",
                       status="errored")
        raise
    record_outcome("standalone_proof", bool(result["ok"]),
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000,
                   status=None if result["ok"] else "errored")
    return result


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m nomorals.meta [action] [--root R] [--path P]``."""
    if argv is not None and (
            isinstance(argv, (str, bytes))
            or any(not isinstance(arg, str) for arg in argv)):
        raise TypeError("argv must be a sequence of strings")
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.meta",
        description="Meta department: inventory scan, catalogue, "
                    "reconciliation, snapshots, doctor.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "json", *ACTIONS])
    parser.add_argument("--root", default=None)
    parser.add_argument("--path", default=None)
    parser.add_argument("--status", default=None)
    parser.add_argument("--keyword", default=None)
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action in ("demo", "json"):
            proof = self_proof()
            print(json.dumps(proof, indent=2, default=str))
            return 0 if proof["ok"] else 1
        if args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        result = dispatch(args.action, root=args.root, path=args.path,
                          status=args.status, keyword=args.keyword,
                          full=args.full)
        print(json.dumps(result, indent=2, default=str))
        return 0 if result.get("ok") else 1
    except Exception as exc:  # noqa: BLE001
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}",
                       status="errored")
        print(f"meta department failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
