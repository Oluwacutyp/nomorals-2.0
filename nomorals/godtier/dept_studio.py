"""Departments studio: parallel/incremental build, metrics, proof.

Direction for the department-contract organ: group scorecard
modules by department, scan evidence over size-balanced parallel
lanes with an incremental (path, size, mtime) cache, grade every
department plus the profile/runtime special, run QA, and sign the
report.  Serial, parallel, and incremental reports are identical;
pool failure falls back to the serial lane (recovery), never to a
partial audit.  Outcomes record into department learning with
true labels, fail-open.  Speed from architecture, never by
cutting completeness or designing down to a minimum spec.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .contract import (
    CONTRACT,
    DEPARTMENTS_DISCLAIMER,
    DEPARTMENTS_SCHEMA,
    DepartmentGrade,
    DepartmentReport,
)
from .contract import (
    SKIP_DIRS as _SKIP_DIRS,
)
from .evidence import (
    EntryEvidence as _EntryEvidence,
)
from .evidence import (
    Evidence as _Evidence,
)
from .evidence import (
    LearningWiring as _LearningWiring,
)
from .evidence import (
    grade_department as _grade_department,
)
from .evidence import (
    read_text as _read,
)
from .profile_runtime import (
    profile_runtime_grade as _profile_runtime_grade,
)
from .records import default_root
from .studio import build_scorecard

__all__ = [
    "build_departments", "clear_caches", "health", "metrics",
    "qa_report", "self_proof",
]

# ---------------------------------------------------------------------------
# Parallel + incremental evidence scanning, metrics, learning, health.
# Evidence per file is pure, so misses fan out over size-balanced
# process lanes and hits serve from a (path, size, mtime) cache;
# merging happens in deterministic sorted file order either way, so
# serial, parallel, and incremental reports are identical.
# ---------------------------------------------------------------------------

_FILE_CACHE: dict[tuple[Any, ...], dict[str, Any]] = {}
_FILE_CACHE_MAX = 30000
_TEXT_CACHE: dict[tuple[Any, ...], str] = {}
_METRICS: dict[str, Any] = {
    "builds": 0, "build_failures": 0, "file_cache_hits": 0,
    "file_cache_misses": 0, "pool_runs": 0, "pool_fallbacks": 0,
    "last_duration_ms": None, "last_departments": None,
    "last_workers": None,
}


def _bump(key: str, amount: int = 1) -> None:
    """Increment one metrics counter (never raises)."""
    _METRICS[key] = int(_METRICS.get(key) or 0) + amount


def metrics() -> dict[str, Any]:
    """Departments-studio metrics: builds, cache, pool, last run."""
    return {**_METRICS, "file_cache_entries": len(_FILE_CACHE),
            "text_cache_entries": len(_TEXT_CACHE)}


def clear_caches() -> dict[str, Any]:
    """Drop incremental evidence/text caches (recovery, re-scan)."""
    _FILE_CACHE.clear()
    _TEXT_CACHE.clear()
    return metrics()


def _record_outcome(action: str, success: bool, *,
                    detail: str = "",
                    latency_ms: float | None = None,
                    status: str | None = None) -> dict[str, Any]:
    """Record one godtier outcome, true labels, fail-open."""
    import os

    if os.environ.get("NM_GODTIER_LEARNING") == "0":
        return {"recorded": False, "error": "learning disabled by env"}
    try:
        from ..core.department_learning import record_outcome

        return record_outcome("godtier", action, bool(success),
                              detail=detail, latency_ms=latency_ms,
                              status=status)
    except Exception as exc:  # noqa: BLE001 - fail-open by contract
        return {"recorded": False, "error": str(exc)}


def health() -> dict[str, Any]:
    """Department health: contract, metrics, cache, learning."""
    total = sum(v[0] for v in CONTRACT.values())
    learning: dict[str, Any] = {"department": "godtier"}
    try:
        from ..core.department_learning import (
            department_learning_stats,
            evolution_targets,
        )

        learning["stats"] = department_learning_stats("godtier")
        learning["evolution_targets"] = evolution_targets(5)
    except Exception as exc:  # noqa: BLE001 - honest absence
        learning["known"] = False
        learning["error"] = str(exc)
    return {"department": "godtier", "schema": DEPARTMENTS_SCHEMA,
            "ok": abs(total - 100.0) < 1e-9,
            "contract_dimensions": sorted(CONTRACT),
            "contract_sum": total, "metrics": metrics(),
            "learning": learning,
            "standalone": "python nomorals/godtier/departments.py "
                          "weakest"}


def _resolve_workers(workers: int | None, files: int) -> int:
    """Lane width: explicit > NM_GODTIER_WORKERS > machine."""
    import os

    if workers is not None and (isinstance(workers, bool)
                                or not isinstance(workers, int)):
        raise TypeError("workers must be an integer "
                        "(0 = every machine lane)")
    if workers is not None and workers < 0:
        raise ValueError("workers must be at least 0 "
                         "(0 = every machine lane)")
    if workers is None:
        raw = os.environ.get("NM_GODTIER_WORKERS", "")
        try:
            workers = int(raw) if raw else None
        except ValueError:
            workers = None
    if workers is None:
        workers = min(8, os.cpu_count() or 1)
    elif workers == 0:
        workers = os.cpu_count() or 1
    workers = max(1, int(workers))
    return 1 if files < 128 else workers


def _scan_one(job: tuple[str, str, str]) -> dict[str, Any]:
    """Scan one file's evidence + learning wiring (lane unit)."""
    dept, rel, path_str = job
    text = _read(Path(path_str))
    evidence = _Evidence()
    evidence.scan(rel, text)
    wiring = _LearningWiring(dept)
    wiring.scan(rel, text)
    return {"dept": dept, "rel": rel, "path": path_str,
            "evidence": evidence.to_state(),
            "wiring": wiring.to_state()}


def _scan_chunk(jobs: list[tuple[str, str, str]]
                ) -> list[dict[str, Any]]:
    """Scan a chunk of files in one worker; per-file recovery."""
    out: list[dict[str, Any]] = []
    for job in jobs:
        try:
            out.append(_scan_one(job))
        except Exception:  # noqa: BLE001 - flagged as empty evidence
            dept, rel, path_str = job
            out.append({"dept": dept, "rel": rel, "path": path_str,
                        "evidence": _Evidence().to_state(),
                        "wiring": _LearningWiring(dept).to_state()})
    return out


def _scan_departments(
        dept_files: dict[str, list[tuple[Path, str]]],
        workers: int | None,
        ) -> dict[str, tuple[_Evidence, _LearningWiring]]:
    """Evidence+wiring per department: cache, parallel lanes, merge."""
    results: dict[tuple[str, str], dict[str, Any]] = {}
    misses: list[tuple[str, str, str, tuple[Any, ...], int]] = []
    for dept in sorted(dept_files):
        for path, rel in dept_files[dept]:
            try:
                stat = path.stat()
                key = (str(path), stat.st_size, stat.st_mtime_ns, dept)
                size = stat.st_size
            except OSError:
                key = (str(path), -1, -1, dept)
                size = 1
            cached = _FILE_CACHE.get(key)
            if cached is not None:
                results[(dept, str(path))] = cached
                _bump("file_cache_hits")
            else:
                misses.append((dept, rel, str(path), key, max(size, 1)))
    if misses:
        _bump("file_cache_misses", len(misses))
        lane_width = _resolve_workers(workers, len(misses))
        _METRICS["last_workers"] = lane_width
        # Size-balanced bins: one huge department must not strand a
        # lane while the others idle (no head-of-line starvation).
        chunk_count = max(1, min(len(misses), lane_width * 4))
        bins: list[list[tuple[str, str, str]]] = \
            [[] for _ in range(chunk_count)]
        loads = [0] * chunk_count
        keys: dict[tuple[str, str], tuple[Any, ...]] = {}
        for dept, rel, path_str, key, size in sorted(
                misses, key=lambda item: -item[4]):
            target = min(range(chunk_count), key=lambda i: loads[i])
            bins[target].append((dept, rel, path_str))
            loads[target] += size
            keys[(dept, path_str)] = key
        jobs = [chunk for chunk in bins if chunk]
        if lane_width > 1 and len(jobs) > 1:
            try:
                from concurrent.futures import ProcessPoolExecutor

                _bump("pool_runs")
                with ProcessPoolExecutor(
                        max_workers=lane_width) as pool:
                    chunk_results = list(pool.map(_scan_chunk, jobs))
            except Exception:  # noqa: BLE001 - recovery: serial lane
                _bump("pool_fallbacks")
                chunk_results = [_scan_chunk(job) for job in jobs]
        else:
            chunk_results = [_scan_chunk(job) for job in jobs]
        for chunk in chunk_results:
            for state in chunk:
                results[(state["dept"], state["path"])] = state
                if len(_FILE_CACHE) >= _FILE_CACHE_MAX:
                    _FILE_CACHE.clear()
                _FILE_CACHE[keys[(state["dept"], state["path"])]] = state
    scanned: dict[str, tuple[_Evidence, _LearningWiring]] = {}
    for dept in sorted(dept_files):
        evidence = _Evidence()
        wiring = _LearningWiring(dept)
        for path, _rel in dept_files[dept]:  # deterministic order
            state = results[(dept, str(path))]
            evidence.merge(_Evidence.from_state(state["evidence"]))
            wiring.merge(_LearningWiring.from_state(state["wiring"]))
        scanned[dept] = (evidence, wiring)
    return scanned


def _cached_text(key: tuple[Any, ...], paths: list[Path],
                 joiner: str = "") -> str:
    """Concatenated text of ``paths``, fingerprint-cached."""
    fingerprint = []
    for path in paths:
        try:
            stat = path.stat()
            fingerprint.append((str(path), stat.st_size,
                                stat.st_mtime_ns))
        except OSError:
            fingerprint.append((str(path), -1, -1))
    cache_key = (key, tuple(fingerprint))
    cached = _TEXT_CACHE.get(cache_key)
    if cached is not None:
        return cached
    text = joiner.join(_read(path) for path in paths)
    if len(_TEXT_CACHE) >= 64:
        _TEXT_CACHE.clear()
    _TEXT_CACHE[cache_key] = text
    return text


def build_departments(root: Path | str | None = None,
                      card: Any = None,
                      learning_stats: dict[str, Any] | None = None,
                      workers: int | None = None,
                      ) -> DepartmentReport:
    """Grade every department under ``root`` (default: discovered repo).

    Deterministic and offline for a given tree by default.
    ``learning_stats`` (department -> department_learning_stats
    dict) is opt-in live evidence from the department-learning
    ledger; when supplied, outcomes that demonstrably landed
    credit learning_evolution.  Evidence scanning is parallel and
    incremental-cached; the report is identical either way.
    Outcomes record with true labels, fail-open.
    """
    import time

    if root is not None and not isinstance(
            root, (str, Path)):
        raise TypeError("root must be a path string")
    if isinstance(root, str) and not root.strip():
        raise ValueError("root must not be blank")
    if learning_stats is not None and not isinstance(
            learning_stats, dict):
        raise TypeError("learning_stats must be a mapping")
    _resolve_workers(workers, 0)
    started = time.perf_counter()
    try:
        report = _build_departments(root, card, learning_stats,
                                    workers)
    except Exception as exc:
        _bump("build_failures")
        _record_outcome(
            "build_departments", False, detail=str(exc),
            latency_ms=(time.perf_counter() - started) * 1000.0,
            status="errored")
        raise
    duration_ms = (time.perf_counter() - started) * 1000.0
    _bump("builds")
    _METRICS["last_duration_ms"] = round(duration_ms, 2)
    _METRICS["last_departments"] = len(report.departments)
    _record_outcome("build_departments", True,
                    detail=f"departments={len(report.departments)}",
                    latency_ms=duration_ms)
    return report


def _build_departments(root: Path | str | None,
                       card: Any,
                       learning_stats: dict[str, Any] | None,
                       workers: int | None) -> DepartmentReport:
    """Pipeline body for :func:`build_departments`."""
    root_path = Path(root) if root is not None else default_root()
    if not root_path.is_dir():
        raise FileNotFoundError(
            f"departments root is not a directory: {root_path}")
    if card is None:
        card = build_scorecard(root_path, workers=workers)
    base = root_path / "nomorals" if (root_path / "nomorals").is_dir() \
        else root_path

    # Group scorecard modules by top-level department.
    by_dept: dict[str, list[Any]] = {}
    for mod in card.modules:
        parts = mod.module.split(".")
        dept = parts[1] if len(parts) > 1 else parts[0]
        by_dept.setdefault(dept, []).append(mod)

    # Surface evidence: tools/<dept>.py, cmdline commands, api.
    tool_names = {p.stem for p in (base / "tools").glob("*.py")} \
        if (base / "tools").is_dir() else set()
    cli_names = {p.stem for p in (base / "cmdline" / "commands").glob("*.py")} \
        if (base / "cmdline" / "commands").is_dir() else set()
    # CLI evidence by content, not filename alone: ``nm godtier``
    # lives in commands/studios.py, and a filename-only scan graded
    # a real CLI surface as absent.  Fingerprint-cached.
    cli_text = _cached_text(
        ("cli", str(base)),
        sorted((base / "cmdline" / "commands").glob("*.py"))
        if (base / "cmdline" / "commands").is_dir() else [])
    # Whole api surface, not an arbitrary first-50 slice: a route in
    # file 51 is still surface evidence.  Fingerprint-cached.
    api_text = _cached_text(
        ("api", str(base)),
        sorted((base / "api").rglob("*.py"))
        if (base / "api").is_dir() else [])
    docs_paths = sorted((root_path / "docs").glob("*.md")) \
        if (root_path / "docs").is_dir() else []
    docs_text = _cached_text(("docs", str(root_path)), docs_paths,
                             joiner="\n")
    docs_text += _cached_text(
        ("root-docs", str(root_path)),
        [root_path / "README.md", root_path / "ARCHITECTURE.md"])
    docs_lower = docs_text.lower()

    # Evidence files per department (package tree or flat module).
    dept_files: dict[str, list[tuple[Path, str]]] = {}
    for dept in sorted(by_dept):
        dept_dir = base / dept
        paths: list[Path] = []
        if dept_dir.is_dir():
            paths = [path for path in sorted(dept_dir.rglob("*.py"))
                     if not any(part in _SKIP_DIRS
                                for part in path.parts)]
        elif dept == base.name and (base / "__init__.py").is_file():
            # The root package itself (module ``nomorals``, i.e.
            # nomorals/__init__.py): its evidence lives in the
            # package __init__, not a sibling nomorals.py — scan it
            # instead of grading the entry corporation on no files.
            paths = [base / "__init__.py"]
        elif (base / f"{dept}.py").is_file():
            # Flat single-module department (bench.py, organs.py, ...):
            # scan the module itself so a full corporation in one file
            # earns its evidence instead of flooring at zero.
            paths = [base / f"{dept}.py"]
        dept_files[dept] = [
            (path, path.relative_to(root_path).as_posix()
             if path.is_relative_to(root_path) else path.as_posix())
            for path in paths]
    scanned = _scan_departments(dept_files, workers)

    departments: list[DepartmentGrade] = []
    for dept in sorted(by_dept):
        modules = by_dept[dept]
        evidence, wiring = scanned[dept]
        # Entry posture is claimed only by single-module departments;
        # scan that one file's AST directly instead of AST-parsing
        # every file in the tree on the evidence lanes.
        entry = None
        if len(modules) == 1 and len(dept_files.get(dept) or []) == 1:
            entry = _EntryEvidence()
            _path, _rel = dept_files[dept][0]
            entry.scan(_rel, _read(_path))
        weakest = min(modules, key=lambda m: (m.score, m.module))
        departments.append(_grade_department(
            dept, "package", modules, evidence,
            {"tool": dept == "tools" or dept in tool_names
             or any(dept in t or t.startswith(dept.rstrip("s"))
                    for t in tool_names),
             "cli": dept == "cmdline" or dept in cli_names
             or any(dept in c or c.startswith(dept.rstrip("s"))
                    for c in cli_names)
             or f"nm {dept}" in cli_text
             or f"nomorals.{dept}." in cli_text
             or f"from ...{dept}." in cli_text
             or f"from ..{dept}." in cli_text,
             "api": f"nomorals.{dept}" in api_text
             or f"/{dept}" in api_text},
            docs_mentions=docs_lower.count(dept.lower()),
            weakest_module=weakest.module,
            learning_wiring=wiring,
            live_learning_stats=(learning_stats or {}).get(dept),
            entry_evidence=entry))

    # Synthetic profile/runtime department over its spanning modules.
    profile_modules = [m for m in card.modules
                       if m.module in ("nomorals.core.profile",
                                       "nomorals.core.runtune",
                                       "nomorals.core.lanes")
                       or m.module.startswith("nomorals.profiles.")]
    if profile_modules or (base / "core" / "profile.py").is_file():
        departments.append(_profile_runtime_grade(
            root_path, base, profile_modules))

    report = DepartmentReport(root=str(root_path),
                              departments=departments)
    report.qa = _qa(report)
    return report


def self_proof(modules: int = 160) -> dict[str, Any]:
    """Standalone proof: synthetic departments, serial == parallel ==
    incremental, QA green, work queue ranked."""
    import tempfile
    import time

    if isinstance(modules, bool) or not isinstance(modules, int):
        raise TypeError("modules must be an integer")
    if modules < 2:
        raise ValueError("modules must be at least 2")
    checks: dict[str, bool] = {}
    timings: dict[str, float] = {}
    with tempfile.TemporaryDirectory(prefix="godtier-dept-proof-") as tmp:
        root = Path(tmp)
        for dept in ("alpha", "beta"):
            pkg = root / "nomorals" / dept
            pkg.mkdir(parents=True)
            (pkg / "__init__.py").write_text(
                f'"""Department {dept}."""\n', encoding="utf-8")
            for i in range(modules // 2):
                (pkg / f"mod_{i:03d}.py").write_text(
                    f'"""Module {i} health metrics pipeline."""\n\n'
                    f'__all__ = ["f{i}"]\n\n\n'
                    f"def f{i}(value: int) -> int:\n"
                    f'    """Return value plus {i}; retry fallback."""\n'
                    "    if value < 0:\n"
                    '        raise ValueError("negative")\n'
                    f"    return value + {i}\n", encoding="utf-8")
        (root / "nomorals" / "__init__.py").write_text(
            '"""Proof package."""\n', encoding="utf-8")
        clear_caches()
        started = time.perf_counter()
        serial = build_departments(root, workers=1)
        timings["serial_s"] = round(time.perf_counter() - started, 4)
        clear_caches()
        started = time.perf_counter()
        parallel = build_departments(root, workers=4)
        timings["parallel_s"] = round(time.perf_counter() - started, 4)
        hits_before = metrics()["file_cache_hits"]
        started = time.perf_counter()
        incremental = build_departments(root, workers=4)
        timings["incremental_s"] = round(
            time.perf_counter() - started, 4)
        checks["serial_equals_parallel"] = \
            serial.to_dict() == parallel.to_dict()
        checks["incremental_equals_serial"] = \
            incremental.to_dict() == serial.to_dict()
        checks["incremental_cache_hits"] = \
            metrics()["file_cache_hits"] > hits_before
        checks["qa_ok"] = bool(serial.qa.get("ok"))
        checks["departments_found"] = \
            {d.department for d in serial.departments} >= {"alpha",
                                                          "beta"}
    proof = {"ok": all(checks.values()), "checks": checks,
             "timings": timings, "metrics": metrics()}
    _record_outcome("departments_self_proof", proof["ok"],
                    detail=f"checks={checks}",
                    status=None if proof["ok"] else "errored")
    return proof


def _qa(report: DepartmentReport) -> dict[str, Any]:
    """Verify the organ's own arithmetic; failure reported, never hidden."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    check("contract-sums-100",
          abs(sum(v[0] for v in CONTRACT.values()) - 100.0) < 1e-9,
          f"{len(CONTRACT)} dimensions")
    check("scores-in-range",
          all(0.0 <= d.score <= 100.0 for d in report.departments),
          f"{len(report.departments)} departments")
    check("dimension-sums-match",
          all(abs(sum(g.score for g in d.dimensions.values())
                  - d.score) < 0.05 for d in report.departments),
          "score equals sum of dimension scores")
    check("every-department-all-dimensions",
          all(set(d.dimensions) == set(CONTRACT)
              for d in report.departments),
          "no dimension silently skipped")
    queue = report.work_queue(50)
    check("work-queue-ranked",
          [q["priority"] for q in queue]
          == sorted((q["priority"] for q in queue), reverse=True),
          f"{len(queue)} gap items")
    check("learning-wiring-measured",
          all("record_calls" in d.dimensions["learning_evolution"]
              .evidence for d in report.departments),
          "learning_evolution credits AST record_outcome wiring, "
          "keywords capped")
    check("speed-never-outweighs-completeness",
          CONTRACT["speed_starvation"][0]
          < sum(v[0] for k, v in CONTRACT.items()
                if k != "speed_starvation"),
          "speed 16 of 100; completeness 84")
    return {"ok": all(c["ok"] for c in checks), "checks": checks,
            "notes": [DEPARTMENTS_DISCLAIMER]}


qa_report = _qa
