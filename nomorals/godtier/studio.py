"""Direction department: the scorecard studio pipeline and sign-off.

Owns the brief (weights, schema), hires the departments
(inventory, grading specialists, aggregation, QA, reporting), runs
the stages in order, and signs the final card.  Speed comes from
architecture, never from cutting the audit:

- **Parallel parsing lanes** — module AST inventory is pure per
  file, so cache misses fan out over a process pool in
  size-balanced chunks and reassemble in deterministic file order;
  parallel and serial runs produce byte-identical cards.  Pool
  failure falls back to serial inspection (recovery), never to a
  crashed or partial audit.  ``NM_GODTIER_WORKERS=1`` forces
  serial; the default scales with the machine and is never
  designed down to the weakest profile.
- **Incremental cache** — per-file facts keyed by (path, size,
  mtime, prefix, test mapping): an unchanged file is never
  re-parsed, a changed file always is.  The test index and the
  whole card are cached the same way (fingerprint-keyed), so the
  tool surface and the departments organ reuse one parse.

Outcomes record into the shared department-learning contract with
true labels (success only on a signed card, errored=failure),
fail-open: learning never breaks the audit it learns from.
Metrics/health/self-proof make the corporation inspectable and
demonstrably standalone.  Signals are proxies, not proof; the
scorecard advises and never gates the owner.
"""

from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable, Sequence

from .aggregation import AggregationDepartment
from .grading import SPECIALISTS
from .inventory import InventoryDepartment, inspect_chunk
from .qa import QADepartment
from .records import (
    COMPONENT_MAX as _COMPONENT_MAX,
)
from .records import (
    SCHEMA,
    ClassInfo,
    ModuleFacts,
    ModuleScore,
    Scorecard,
    grade_for,
)
from .reporting import ReportingDepartment

__all__ = [
    "ScorecardStudio", "build_scorecard", "cache_stats",
    "clear_caches", "health", "learning_stats", "metrics",
    "resolve_workers", "self_proof",
]

DEPARTMENT = "godtier"
_PARALLEL_MIN_FILES = 128
_FACT_CACHE_MAX = 20000
_CACHE: dict[tuple[str, tuple[int, int, int]], Scorecard] = {}
_FACT_CACHE: dict[tuple[Any, ...],
                  tuple[ModuleFacts, list[ClassInfo]]] = {}
_TEST_INDEX_CACHE: dict[tuple[Any, ...],
                        tuple[dict[str, list[str]], int]] = {}
_LOCK = threading.Lock()
_METRICS: dict[str, Any] = {
    "builds": 0, "build_failures": 0, "card_cache_hits": 0,
    "fact_cache_hits": 0, "fact_cache_misses": 0,
    "files_parsed": 0, "pool_runs": 0, "pool_fallbacks": 0,
    "test_index_cache_hits": 0, "last_duration_ms": None,
    "last_modules": None, "last_workers": None,
}


def _bump(key: str, amount: int = 1) -> None:
    """Increment one metrics counter (thread-safe, never raises)."""
    with _LOCK:
        _METRICS[key] = int(_METRICS.get(key) or 0) + amount


def resolve_workers(workers: int | None = None,
                    files: int = 0) -> int:
    """Parallel lane width: explicit > env > machine, never capped
    down to a weakest profile; small scans stay serial (pool
    startup would cost more than the parse)."""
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
    if files and files < _PARALLEL_MIN_FILES:
        return 1
    return workers


def _record_outcome(action: str, success: bool, *,
                    detail: str = "",
                    latency_ms: float | None = None,
                    status: str | None = None) -> dict[str, Any]:
    """Record one godtier outcome, true labels, fail-open."""
    if os.environ.get("NM_GODTIER_LEARNING") == "0":
        return {"recorded": False, "error": "learning disabled by env"}
    try:
        from ..core.department_learning import record_outcome

        return record_outcome("godtier", action, bool(success),
                              detail=detail, latency_ms=latency_ms,
                              status=status)
    except Exception as exc:  # noqa: BLE001 - fail-open by contract
        return {"recorded": False, "error": str(exc)}


def learning_stats() -> dict[str, Any]:
    """Godtier outcomes + evolution targets from the shared ledger."""
    try:
        from ..core.department_learning import (
            department_learning_stats,
            evolution_targets,
        )

        return {"department": DEPARTMENT,
                "stats": department_learning_stats(DEPARTMENT),
                "evolution_targets": evolution_targets(5)}
    except Exception as exc:  # noqa: BLE001 - honest absence
        return {"department": DEPARTMENT, "known": False,
                "error": str(exc)}


def metrics() -> dict[str, Any]:
    """Studio metrics: builds, cache behaviour, pool, last run."""
    with _LOCK:
        snapshot = dict(_METRICS)
    snapshot.update(cache_stats())
    return snapshot


def cache_stats() -> dict[str, Any]:
    """Incremental-cache occupancy (facts, test index, whole card)."""
    return {"fact_cache_entries": len(_FACT_CACHE),
            "test_index_cache_entries": len(_TEST_INDEX_CACHE),
            "card_cache_entries": len(_CACHE)}


def clear_caches() -> dict[str, Any]:
    """Drop every incremental cache (recovery / forced re-parse)."""
    _CACHE.clear()
    _FACT_CACHE.clear()
    _TEST_INDEX_CACHE.clear()
    return cache_stats()


def health() -> dict[str, Any]:
    """Department health: specialists, weights, metrics, learning."""
    total = sum(_COMPONENT_MAX.values())
    return {
        "department": DEPARTMENT,
        "schema": SCHEMA,
        "ok": abs(total - 100.0) < 1e-9 and len(SPECIALISTS) == 7,
        "specialists": [s.component for s in SPECIALISTS],
        "weights_sum": total,
        "metrics": metrics(),
        "learning": learning_stats(),
        "standalone": "python -m nomorals.godtier.scorecard summary",
    }


def _fast_fingerprint(starts: Sequence[Path]) -> tuple[int, int, int]:
    """Order-independent (count, size, newest mtime) tree fingerprint.

    ``os.scandir`` walk without sorting: fingerprinting must be far
    cheaper than the parse it guards, or the cache is decoration.
    """
    count = size = newest = 0
    stack = [str(s) for s in starts]
    skip = {"__pycache__", ".git", ".venv", "venv", "node_modules"}
    while stack:
        current = stack.pop()
        try:
            entries = list(os.scandir(current))
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    if entry.name not in skip:
                        stack.append(entry.path)
                elif entry.name.endswith(".py"):
                    stat = entry.stat(follow_symlinks=False)
                    count += 1
                    size += stat.st_size
                    newest = max(newest, stat.st_mtime_ns)
            except OSError:
                continue
    return count, size, newest


def _fingerprint(base: Path, tests_root: Path) -> tuple[int, int, int]:
    """Cheap tree fingerprint for the in-process card cache."""
    return _fast_fingerprint([base, tests_root / "tests"])


class ScorecardStudio:
    """Direction: owns the brief and pipeline, signs the final card."""

    name = "direction"
    mandate = ("set weights and quality bar, run departments in "
               "pipeline order, sign the card")

    def __init__(self, workers: int | None = None) -> None:
        self.inventory = InventoryDepartment()
        self.specialists = SPECIALISTS
        self.aggregation = AggregationDepartment()
        self.qa = QADepartment()
        self.reporting = ReportingDepartment()
        self.workers = workers

    def departments(self) -> list[dict[str, Any]]:
        """Inspectable department roster for JSON/text output."""
        return [
            {"name": self.name, "mandate": self.mandate},
            {"name": InventoryDepartment.name,
             "mandate": InventoryDepartment.mandate},
            {"name": "grading",
             "mandate": "one specialist per signal, independently judged",
             "specialists": [
                 {"component": s.component, "max_score": s.max_score,
                  "mandate": s.mandate} for s in self.specialists]},
            {"name": AggregationDepartment.name,
             "mandate": AggregationDepartment.mandate},
            {"name": QADepartment.name, "mandate": QADepartment.mandate},
            {"name": ReportingDepartment.name,
             "mandate": ReportingDepartment.mandate},
        ]

    def _grade(self, facts: ModuleFacts) -> ModuleScore:
        """Assemble one module's score from specialist verdicts."""
        if facts.parse_error:
            return ModuleScore(
                module=facts.module, path=facts.path,
                package=facts.package, layer=facts.layer,
                kind=facts.kind, lines=facts.lines, score=0.0,
                grade=grade_for(0.0),
                components={k: 0.0 for k in _COMPONENT_MAX},
                flags=["syntax-error"],
                next_actions=["fix the syntax error; nothing else "
                              "can be graded"],
                stub_markers=facts.stub_markers,
                test_files=facts.test_files,
                parse_error=facts.parse_error)
        components: dict[str, float] = {}
        flags: list[str] = []
        actions: list[str] = []
        for specialist in self.specialists:
            verdict = specialist.grade(facts)
            components[verdict.component] = verdict.score
            flags.extend(verdict.flags)
            actions.extend(verdict.next_actions)
        score = round(sum(components.values()), 2)
        return ModuleScore(
            module=facts.module, path=facts.path, package=facts.package,
            layer=facts.layer, kind=facts.kind, lines=facts.lines,
            score=score, grade=grade_for(score), components=components,
            flags=flags, next_actions=actions, classes=facts.classes,
            functions=facts.functions, public_names=facts.public_names,
            has_all=bool(facts.all_names),
            has_docstring=facts.has_docstring,
            docstring_coverage=facts.docstring_coverage,
            typing_coverage=facts.typing_coverage,
            error_handling_functions=facts.error_handling_functions,
            bare_excepts=facts.bare_excepts,
            stub_markers=facts.stub_markers,
            stub_bodies=facts.stub_bodies,
            not_implemented=facts.not_implemented,
            longest_function=facts.longest_function,
            internal_imports=facts.internal_imports,
            test_files=facts.test_files)

    def _test_index(self, tests_root: Path, prefix: str
                    ) -> tuple[dict[str, list[str]], int]:
        """Test-evidence index, incremental-cached by fingerprint."""
        key = (str(tests_root), prefix,
               _fast_fingerprint([tests_root / "tests"]))
        cached = _TEST_INDEX_CACHE.get(key)
        if cached is not None:
            _bump("test_index_cache_hits")
            return cached
        result = self.inventory.test_index(tests_root, prefix)
        _TEST_INDEX_CACHE.clear()
        _TEST_INDEX_CACHE[key] = result
        return result

    def _inspect_all(self, files: list[Path], base: Path,
                     tests_root: Path, prefix: str,
                     resolve_test_index: Callable[
                         [], tuple[dict[str, list[str]], int]],
                     workers: int | None,
                     ) -> tuple[list[tuple[ModuleFacts,
                                           list[ClassInfo]]],
                                dict[str, list[str]], int]:
        """Inventory every file: incremental cache + parallel lanes.

        Cache hits are served in place; misses are size-balanced
        into chunks for the process pool (or inspected serially for
        small scans / single-worker machines).  The test-evidence
        index resolves concurrently (its scan overlaps the parse
        lanes instead of serialising ahead of them) and the test
        mapping is applied to result copies, so the fact cache key
        never depends on test files.  Results always reassemble in
        deterministic file order.
        """
        results: list[tuple[ModuleFacts, list[ClassInfo]] | None] = \
            [None] * len(files)
        misses: list[tuple[int, Path, list[str], tuple[Any, ...]]] = []
        for idx, path in enumerate(files):
            try:
                stat = path.stat()
                key: tuple[Any, ...] = (
                    str(path), stat.st_size, stat.st_mtime_ns, prefix)
            except OSError:
                key = (str(path), -1, -1, prefix)
            cached = _FACT_CACHE.get(key)
            if cached is not None:
                results[idx] = cached
                _bump("fact_cache_hits")
            else:
                misses.append((idx, path, [], key))
        if misses:
            _bump("fact_cache_misses", len(misses))
            _bump("files_parsed", len(misses))
            lane_width = resolve_workers(
                workers if workers is not None else self.workers,
                files=len(misses))
            with _LOCK:
                _METRICS["last_workers"] = lane_width
            inspected = self._inspect_misses(
                misses, base, tests_root, prefix, lane_width)
            for (idx, _path, _tf, key), pair in zip(misses, inspected):
                results[idx] = pair
                if len(_FACT_CACHE) >= _FACT_CACHE_MAX:
                    _FACT_CACHE.clear()
                _FACT_CACHE[key] = pair
        test_index, test_count = resolve_test_index()
        final: list[tuple[ModuleFacts, list[ClassInfo]]] = []
        for pair in results:
            if pair is None:  # pragma: no cover - defensive
                continue
            facts, classes = pair
            # Copy mutable fields + apply the current test mapping:
            # callers can never poison the shared incremental cache,
            # and a changed test tree re-maps without re-parsing.
            final.append((
                replace(facts,
                        public_names=list(facts.public_names),
                        test_files=self.inventory.tests_for(
                            facts.module, test_index)),
                list(classes)))
        return final, test_index, test_count

    @staticmethod
    def _module_name(path: Path, base: Path, prefix: str) -> str:
        """Dotted module name for a file (mirrors inventory rules)."""
        rel_parts = [p for p in
                     path.relative_to(base).with_suffix("").parts
                     if p != "__init__"]
        return ".".join([prefix, *rel_parts]) if prefix \
            else ".".join(rel_parts)

    def _inspect_misses(self, misses: list[tuple[int, Path,
                                                 list[str],
                                                 tuple[Any, ...]]],
                        base: Path, tests_root: Path, prefix: str,
                        lane_width: int,
                        ) -> list[tuple[ModuleFacts, list[ClassInfo]]]:
        """Parse cache misses, parallel when wide enough to pay."""
        jobs = self._chunk_jobs(misses, base, tests_root, prefix,
                                lane_width)
        if lane_width > 1 and len(jobs) > 1:
            try:
                _bump("pool_runs")
                with ProcessPoolExecutor(
                        max_workers=lane_width) as pool:
                    chunk_results = list(pool.map(inspect_chunk, jobs))
            except Exception:  # noqa: BLE001 - recovery: serial lane
                _bump("pool_fallbacks")
                chunk_results = [inspect_chunk(job) for job in jobs]
        else:
            chunk_results = [inspect_chunk(job) for job in jobs]
        # Chunks were built in miss order; flattening restores it.
        ordered: list[tuple[ModuleFacts, list[ClassInfo]]] = []
        by_index: dict[int, tuple[ModuleFacts, list[ClassInfo]]] = {}
        for job, pairs in zip(jobs, chunk_results):
            for miss_idx, pair in zip(job["indices"], pairs):
                by_index[miss_idx] = pair
        for miss_idx, _path, _tf, _key in misses:
            ordered.append(by_index[miss_idx])
        return ordered

    @staticmethod
    def _chunk_jobs(misses: list[tuple[int, Path, list[str],
                                       tuple[Any, ...]]],
                    base: Path, tests_root: Path, prefix: str,
                    lane_width: int) -> list[dict[str, Any]]:
        """Size-balanced chunks (largest files first, greedy bins).

        One huge monolith must not strand a lane while others idle:
        bins fill by bytes, not by file count.  Indices ride along
        so reassembly is exact regardless of completion order.
        """
        chunk_count = max(1, min(len(misses), lane_width * 4))
        bins: list[list[tuple[int, Path, list[str]]]] = \
            [[] for _ in range(chunk_count)]
        loads = [0] * chunk_count
        sized = []
        for idx, path, test_files, key in misses:
            sized.append((int(key[1]) if isinstance(key[1], int)
                          and key[1] > 0 else 1, idx, path, test_files))
        for size, idx, path, test_files in sorted(
                sized, key=lambda item: -item[0]):
            target = min(range(chunk_count), key=lambda i: loads[i])
            bins[target].append((idx, path, test_files))
            loads[target] += size
        return [{"base": base, "root": tests_root, "prefix": prefix,
                 "indices": [idx for idx, _p, _t in chunk],
                 "files": [(path, test_files)
                           for _idx, path, test_files in chunk]}
                for chunk in bins if chunk]

    def run(self, root: Path | str | None = None,
            workers: int | None = None) -> Scorecard:
        """Run the full pipeline over ``root`` (default: discovered)."""
        from .records import default_root

        root_path = Path(root) if root is not None else default_root()
        if not root_path.is_dir():
            raise FileNotFoundError(
                f"scorecard root is not a directory: {root_path}")
        pipeline: list[dict[str, Any]] = []

        def stage(name: str, department: str, **outputs: Any) -> None:
            pipeline.append({"stage": name, "department": department,
                             "outputs": outputs})

        base, prefix, tests_root = self.inventory.resolve_layout(root_path)
        stage("direction:brief", "direction", root=str(tests_root),
              prefix=prefix, schema=SCHEMA,
              weights=dict(sorted(_COMPONENT_MAX.items())))
        files = self.inventory.discover(base, prefix)
        stage("inventory:discover", "inventory", modules=len(files))
        # Test-evidence scan overlaps the parse lanes (separate
        # thread; the pool workers are separate processes).
        index_box: dict[str, Any] = {}

        def _scan_test_index() -> None:
            try:
                index_box["result"] = self._test_index(
                    tests_root, prefix)
            except BaseException as exc:  # noqa: BLE001 - re-raised
                index_box["error"] = exc

        index_thread = threading.Thread(
            target=_scan_test_index, name="godtier-test-index",
            daemon=True)
        index_thread.start()

        def resolve_test_index() -> tuple[dict[str, list[str]], int]:
            index_thread.join()
            if "error" in index_box:
                raise index_box["error"]
            return index_box["result"]

        inspected, test_index, test_count = self._inspect_all(
            files, base, tests_root, prefix, resolve_test_index,
            workers)
        stage("inventory:test-evidence", "inventory",
              test_files=test_count, mapped_names=len(test_index))
        modules: list[ModuleScore] = []
        classes: list[ClassInfo] = []
        for facts, mod_classes in inspected:
            modules.append(self._grade(facts))
            classes.extend(mod_classes)
        modules.sort(key=lambda m: m.module)
        classes.sort(key=lambda c: (c.module, c.line, c.qualname))
        stage("inventory:ast-parse", "inventory",
              modules=len(modules), classes=len(classes),
              functions=sum(m.functions for m in modules),
              parse_errors=sum(1 for m in modules if m.parse_error))
        stage("grading:specialists", "grading",
              specialists=[s.component for s in self.specialists],
              modules_graded=len(modules))
        packages = self.aggregation.packages(modules, prefix)
        stage("aggregation:packages-layers", "aggregation",
              packages=len(packages))
        card = Scorecard(root=str(tests_root), prefix=prefix,
                         modules=modules, classes=classes,
                         packages=packages,
                         test_files_scanned=test_count)
        qa = self.qa.verify(card)
        stage("qa:verify-proxies", "qa", ok=qa["ok"],
              checks=len(qa["checks"]),
              failed=[c["check"] for c in qa["checks"] if not c["ok"]])
        stage("reporting:rank-and-recommend", "reporting",
              work_queue="weakest modules with flags and next actions")
        card.studio = {
            "departments": self.departments(),
            "pipeline": pipeline,
            "qa": qa,
        }
        return card


def build_scorecard(root: Path | str | None = None,
                    use_cache: bool = False,
                    workers: int | None = None) -> Scorecard:
    """Run the studio over ``root``; optionally serve an unchanged tree
    from the in-process cache (keyed by file count/size/mtime).

    Every build refreshes the cache, so a first uncached build makes
    later cached calls (the tool surface) fast; the incremental
    per-file cache makes even an uncached rebuild re-parse only
    changed files.  Parses source only; target modules are never
    imported.  Outcomes record with true labels, fail-open.
    """
    from .records import default_root

    if root is not None and not isinstance(
            root, (str, os.PathLike)):
        raise TypeError("root must be a path string")
    if isinstance(root, str) and not root.strip():
        raise ValueError("root must not be blank")
    if not isinstance(use_cache, bool):
        raise TypeError("use_cache must be a boolean "
                        "('false' is never truthy)")
    resolve_workers(workers)
    started = time.perf_counter()
    root_path = Path(root) if root is not None else default_root()
    if not root_path.is_dir():
        _bump("build_failures")
        _record_outcome("build_scorecard", False,
                        detail=f"root not a directory: {root_path}",
                        status="errored")
        raise FileNotFoundError(
            f"scorecard root is not a directory: {root_path}")
    studio = ScorecardStudio(workers=workers)
    base, _prefix, tests_root = studio.inventory.resolve_layout(root_path)
    cache_key = (str(base), _fingerprint(base, tests_root))
    if use_cache and cache_key in _CACHE:
        _bump("card_cache_hits")
        return _CACHE[cache_key]
    try:
        card = studio.run(root_path)
    except Exception as exc:
        _bump("build_failures")
        _record_outcome(
            "build_scorecard", False, detail=str(exc),
            latency_ms=(time.perf_counter() - started) * 1000.0,
            status="errored")
        raise
    _CACHE.clear()
    _CACHE[cache_key] = card
    duration_ms = (time.perf_counter() - started) * 1000.0
    _bump("builds")
    with _LOCK:
        _METRICS["last_duration_ms"] = round(duration_ms, 2)
        _METRICS["last_modules"] = len(card.modules)
    _record_outcome("build_scorecard", True,
                    detail=f"modules={len(card.modules)}",
                    latency_ms=duration_ms)
    return card


def self_proof(modules: int = 160) -> dict[str, Any]:
    """Standalone proof: synthetic tree, serial == parallel ==
    incremental, strong beats stub, QA green.  Demonstrably operable
    alone, not merely in theory."""
    import tempfile

    if isinstance(modules, bool) or not isinstance(modules, int):
        raise TypeError("modules must be an integer")
    if modules < 1:
        raise ValueError("modules must be at least 1")
    checks: dict[str, bool] = {}
    timings: dict[str, float] = {}
    with tempfile.TemporaryDirectory(prefix="godtier-proof-") as tmp:
        root = Path(tmp)
        pkg = root / "nomorals" / "core"
        pkg.mkdir(parents=True)
        (root / "nomorals" / "__init__.py").write_text(
            '"""Proof package."""\n', encoding="utf-8")
        (pkg / "__init__.py").write_text("", encoding="utf-8")
        for i in range(modules):
            (pkg / f"mod_{i:03d}.py").write_text(
                f'"""Module {i}."""\n\n__all__ = ["f{i}"]\n\n\n'
                f"def f{i}(value: int) -> int:\n"
                f'    """Return value plus {i}."""\n'
                "    if value < 0:\n"
                '        raise ValueError("negative")\n'
                f"    return value + {i}\n", encoding="utf-8")
        (pkg / "stub.py").write_text(
            "def do_thing(x):\n    pass\n", encoding="utf-8")
        tests = root / "tests"
        tests.mkdir()
        (tests / "test_mod_000.py").write_text(
            "from nomorals.core.mod_000 import f0\n", encoding="utf-8")
        clear_caches()
        started = time.perf_counter()
        serial = ScorecardStudio(workers=1).run(root)
        timings["serial_s"] = round(time.perf_counter() - started, 4)
        clear_caches()
        started = time.perf_counter()
        parallel = ScorecardStudio(workers=4).run(root)
        timings["parallel_s"] = round(time.perf_counter() - started, 4)
        hits_before = metrics()["fact_cache_hits"]
        started = time.perf_counter()
        incremental = ScorecardStudio(workers=4).run(root)
        timings["incremental_s"] = round(
            time.perf_counter() - started, 4)
        checks["serial_equals_parallel"] = \
            serial.to_dict() == parallel.to_dict()
        checks["incremental_equals_serial"] = \
            incremental.to_dict() == serial.to_dict()
        checks["incremental_cache_hits"] = \
            metrics()["fact_cache_hits"] > hits_before
        by_name = {m.module: m for m in serial.modules}
        checks["strong_beats_stub"] = \
            by_name["nomorals.core.mod_000"].score \
            > by_name["nomorals.core.stub"].score
        checks["qa_ok"] = bool(serial.studio["qa"]["ok"])
        checks["work_queue_paths_exist"] = all(
            (root / item["path"]).is_file()
            for item in serial.summary_dict()["work_queue"])
    proof = {"ok": all(checks.values()), "checks": checks,
             "timings": timings, "modules": modules,
             "metrics": metrics()}
    _record_outcome("self_proof", proof["ok"],
                    detail=f"checks={checks}",
                    status=None if proof["ok"] else "errored")
    return proof
